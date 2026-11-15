"""Synthetic Ladybug recovery and answer-contract controls; no live model calls."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from context_manager.catalog import Catalog
from context_manager.engine import Readers,Inference
from context_manager.answers import answer_context,_complete_source
from context_layer.library import Library

def plan(kind='quotes',quotes=None,follow=None,calc=None):
    value={'kind':kind,'quotes':quotes or [],'calculation':calc,'follow_document_ids':follow or [],'read_chunk_ids':[]}
    return {'choices':[{'message':{'content':json.dumps(value)},'finish_reason':'stop'}]}

class AnswerPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.catalog=Catalog(self.temp.name);self.pid=self.catalog.create_project('Synthetic recovery')['id']
        self.lib=Library(self.catalog.project_home(self.pid));self.data={'documents':[],'chunks':[],'vectors':[],'edges':[]}
        texts={'seed':['House Delta has 3 items at 1273 cents each and shipping fee of 219 cents. Reference: Q77.'],
               'middle':['Account Q77 links the household record to agreement E9.'],
               'end':['Weather note.','Unrelated appliance note.','Agreement E9 filter interval is 143 days.','Account Q77 has credit of 500 cents.'],
               'orphan':['Unconnected account has credit of 500 cents.'],
               'long':['Fictional long source '+('x'*4500)+' TAIL-FOUND']}
        for did,chunks in texts.items():
            original=self.lib.home/'inbox'/(did+'.txt');original.write_text('\n'.join(chunks));digest,key=self.lib.preserve(original)
            self.data['documents'].append({'id':did,'title':did+'.txt','scope':'project','version':digest,'review_state':'text-extracted','format':'.txt','object_key':key,'sha256':digest})
            for n,text in enumerate(chunks):
                self.data['chunks'].append({'id':did+'-'+str(n),'doc_id':did,'text':text,'scope':'project','location':'synthetic '+str(n),'method':'synthetic','offset':0});self.data['vectors'].append([1.0]+[0.0]*767)
        self.data['edges']=[{'source':'seed','target':'middle','evidence_chunk_id':'seed-0'},{'source':'middle','target':'end','evidence_chunk_id':'middle-0'}]
        self.generation=self.lib.publish(self.data,self.catalog.profile['embedding_model'],'synthetic-control')['generation'];self.readers=Readers(self.catalog)
    def tearDown(self):self.readers.close();self.temp.cleanup()
    def first(self):return {'generation':self.generation,'evidence':[self.readers.evidence(self.pid,'seed-0',self.generation)],'truncated':True}
    def test_two_hop_recovery_can_select_third_chunk(self):
        with patch.object(self.readers,'search',return_value=self.first()),patch.object(Inference,'request',side_effect=[plan('need_more',follow=['seed']),plan(quotes=[{'chunk_id':'end-2','quote':'filter interval is 143 days.'}])]) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'What is the filter interval in agreement E9?')
        self.assertEqual(result['answer_status'],'source_quotes');self.assertIn('143 days',result['answer']);self.assertEqual(model.call_count,2)
        self.assertIn('end-2',{e['chunk_id'] for e in result['evidence']})
    def test_generation_is_pinned_after_a_new_publication(self):
        changed=copy.deepcopy(self.data);next(c for c in changed['chunks'] if c['id']=='end-2')['text']='Agreement E9 filter interval is 999 days.'
        new=self.lib.publish(changed,self.catalog.profile['embedding_model'],'synthetic-revision')['generation']
        self.assertNotEqual(new,self.generation);self.assertIn('143 days',self.readers.evidence(self.pid,'end-2',self.generation)['text']);self.assertIn('999 days',self.readers.evidence(self.pid,'end-2',new)['text'])
    def test_pagination_recovers_tail_of_oversized_imported_chunk(self):
        first=self.readers.evidence(self.pid,'long-0',self.generation,0,4000);second=self.readers.evidence(self.pid,'long-0',self.generation,first['next_offset'],4000)
        self.assertIsNotNone(first['next_offset']);self.assertIsNone(second['next_offset']);self.assertTrue(second['text'].endswith('TAIL-FOUND'))
        self.assertEqual(first['text']+second['text'],next(c['text'] for c in self.data['chunks'] if c['id']=='long-0'))
    def inputs(self,credit='end-3'):
        return [{'name':'quantity','chunk_id':'seed-0','quote':'3 items','value':3,'unit':'count'},
                {'name':'unit_price_cents','chunk_id':'seed-0','quote':'1273 cents each','value':1273,'unit':'cents'},
                {'name':'shipping_cents','chunk_id':'seed-0','quote':'shipping fee of 219 cents','value':219,'unit':'cents'},
                {'name':'credit_cents','chunk_id':credit,'quote':'credit of 500 cents','value':500,'unit':'cents'}]
    def test_calculation_follows_real_document_links_and_blocks_orphan(self):
        result=self.readers.calculate(self.pid,'order_total',self.inputs(),'House Delta',self.generation);self.assertEqual(result['value'],3538)
        with self.assertRaises(ValueError):self.readers.calculate(self.pid,'order_total',self.inputs('orphan-0'),'House Delta',self.generation)
    def test_validation_failure_has_specific_repair_feedback(self):
        first=self.first();first['evidence'].append(self.readers.evidence(self.pid,'end-3',self.generation));bad=self.inputs();bad[2]['value']=0
        with patch.object(self.readers,'search',return_value=first),patch.object(Inference,'request',side_effect=[plan('calculation',calc={'operation':'order_total','subject':'House Delta','inputs':bad}),plan('calculation',calc={'operation':'order_total','subject':'House Delta','inputs':self.inputs()})]) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'What is the exact order total?')
        self.assertEqual(result['calculation']['value'],3538);second_payload=model.call_args_list[1].args[1];self.assertIn('amount and unit',json.loads(second_payload['messages'][1]['content'])['previous_plan_error'])
    def test_matching_source_quote_is_not_a_general_relevance_judge(self):
        first=self.first();first['evidence'].append(self.readers.evidence(self.pid,'end-0',self.generation))
        with patch.object(self.readers,'search',return_value=first),patch.object(Inference,'request',return_value=plan(quotes=[{'chunk_id':'end-0','quote':'Weather note.'}])):
            result=answer_context(self.readers,self.catalog,self.pid,'What is the filter interval?')
        self.assertEqual(result['answer_status'],'source_quotes');self.assertIn('not a general semantic accuracy score',result['validation_scope'])
    def test_display_keeps_negation_when_model_crops_the_quote(self):
        changed=copy.deepcopy(self.data);next(c for c in changed['chunks'] if c['id']=='end-0')['text']='Payment was received and is not overdue.'
        self.generation=self.lib.publish(changed,self.catalog.profile['embedding_model'],'negation-control')['generation']
        first=self.first();first['evidence'].append(self.readers.evidence(self.pid,'end-0',self.generation))
        with patch.object(self.readers,'search',return_value=first),patch.object(Inference,'request',return_value=plan(quotes=[{'chunk_id':'end-0','quote':'overdue'}])):
            result=answer_context(self.readers,self.catalog,self.pid,'Was payment overdue?')
        self.assertIn('not overdue',result['answer']);self.assertEqual(result['answer'],'Payment was received and is not overdue. [end-0]')
    def test_repairs_preserve_previous_draft_and_all_errors(self):
        first=self.first();first['evidence'].append(self.readers.evidence(self.pid,'end-3',self.generation));bad=self.inputs();bad[0]['name']='quantity count'
        responses=[plan('calculation',calc={'operation':'order_total','subject':'House Delta','inputs':bad}),
                   plan('calculation',calc={'operation':'order_total','subject':'House Delta total','inputs':self.inputs()}),
                   plan('calculation',calc={'operation':'order_total','subject':'House Delta','inputs':self.inputs()})]
        with patch.object(self.readers,'search',return_value=first),patch.object(Inference,'request',side_effect=responses) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'What is the order total?')
        self.assertEqual(result['calculation']['value'],3538);third=json.loads(model.call_args_list[2].args[1]['messages'][1]['content'])
        self.assertEqual(len(third['validation_errors']),2);self.assertEqual(third['previous_plan']['calculation']['subject'],'House Delta total')
    def test_fact_after_first_evidence_page_is_not_falsely_rejected(self):
        changed=copy.deepcopy(self.data)
        text=('Fictional archived background note. '*145)+'Agreement E9 battery interval is 211 days.'
        next(c for c in changed['chunks'] if c['id']=='long-0')['text']=text
        self.generation=self.lib.publish(changed,self.catalog.profile['embedding_model'],'long-fact')['generation']
        with self.readers.open(self.pid,self.generation) as reader:whole={**reader.piece(reader.chunks['long-0']),'generation':self.generation}
        first={'generation':self.generation,'evidence':[whole],'truncated':False}
        with patch.object(self.readers,'search',return_value=first),patch.object(Inference,'request',return_value=plan(quotes=[{'chunk_id':'long-0','quote':'Agreement E9 battery interval is 211 days.'}])) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'What is the battery interval?')
        self.assertEqual(result['answer_status'],'source_quotes');self.assertIn('211 days',result['answer']);self.assertEqual(model.call_count,1)
    def test_source_pagination_must_keep_identity_and_generation(self):
        first={'chunk_id':'a','generation':'g1','text':'abcd','next_offset':4}
        with self.assertRaisesRegex(ValueError,'generation'):_complete_source(first,lambda offset:{'chunk_id':'a','generation':'g2','text':'tail','next_offset':None})
    def test_source_pagination_cannot_repeat_offset(self):
        first={'chunk_id':'a','generation':'g1','text':'abcd','next_offset':4}
        with self.assertRaisesRegex(ValueError,'pagination'):_complete_source(first,lambda offset:{'chunk_id':'a','generation':'g1','text':'tail','next_offset':4})
    def test_source_pagination_stops_at_character_bound(self):
        first={'chunk_id':'a','generation':'g1','text':'abcd','next_offset':4}
        with self.assertRaisesRegex(ValueError,'limit'):_complete_source(first,lambda offset:{'chunk_id':'a','generation':'g1','text':'tail','next_offset':None},max_chars=6)
    def adjustment_fixture(self):
        changed=copy.deepcopy(self.data)
        next(c for c in changed['chunks'] if c['id']=='seed-0')['text']='House Delta has base of 2400 cents and signed adjustment of - 1599 cents.'
        self.generation=self.lib.publish(changed,self.catalog.profile['embedding_model'],'signed-intent')['generation']
        inputs=[{'name':'base','chunk_id':'seed-0','quote':'base of 2400 cents','value':2400,'unit':'cents'},
                {'name':'adjustment','chunk_id':'seed-0','quote':'signed adjustment of - 1599 cents','value':-1599,'unit':'cents'}]
        return inputs
    def test_correct_inputs_wrong_operation_is_repaired(self):
        inputs=self.adjustment_fixture();calc={'operation':'difference','subject':'House Delta','inputs':inputs}
        fixed={**calc,'operation':'sum'}
        with patch.object(self.readers,'search',return_value=self.first()),patch.object(Inference,'request',side_effect=[plan('calculation',calc=calc),plan('calculation',calc=fixed)]) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'What is the net amount after adding its signed adjustment to its base?')
        self.assertEqual(result['calculation']['value'],801);self.assertEqual(model.call_count,2)
        second=json.loads(model.call_args_list[1].args[1]['messages'][1]['content']);self.assertIn('explicitly asks to add',second['previous_plan_error'])
    def test_explicit_difference_of_signed_values_remains_valid(self):
        inputs=self.adjustment_fixture();calc={'operation':'difference','subject':'House Delta','inputs':inputs}
        with patch.object(self.readers,'search',return_value=self.first()),patch.object(Inference,'request',return_value=plan('calculation',calc=calc)) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'What is the difference between the base and its signed adjustment?')
        self.assertEqual(result['calculation']['value'],3999);self.assertEqual(model.call_count,1)
    def test_negated_add_instruction_does_not_force_addition(self):
        inputs=self.adjustment_fixture();calc={'operation':'difference','subject':'House Delta','inputs':inputs}
        with patch.object(self.readers,'search',return_value=self.first()),patch.object(Inference,'request',return_value=plan('calculation',calc=calc)) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'Do not add these figures; how much larger is the base than the signed adjustment?')
        self.assertEqual(result['calculation']['value'],3999);self.assertEqual(model.call_count,1)
    def test_add_with_negated_subtract_still_requires_addition(self):
        inputs=self.adjustment_fixture();wrong={'operation':'difference','subject':'House Delta','inputs':inputs};fixed={**wrong,'operation':'sum'}
        with patch.object(self.readers,'search',return_value=self.first()),patch.object(Inference,'request',side_effect=[plan('calculation',calc=wrong),plan('calculation',calc=fixed)]) as model:
            result=answer_context(self.readers,self.catalog,self.pid,'Add its base and signed adjustment; do not subtract the negative adjustment.')
        self.assertEqual(result['calculation']['value'],801);self.assertEqual(model.call_count,2)
    def test_calculation_can_bind_inputs_beyond_first_source_page(self):
        changed=copy.deepcopy(self.data);text=('Fictional archived background note. '*145)+'Order L91 contains 3 items at 1000 cents each; credit of 500 cents and shipping fee of 200 cents.'
        next(c for c in changed['chunks'] if c['id']=='seed-0')['text']=text
        self.generation=self.lib.publish(changed,self.catalog.profile['embedding_model'],'long-calculation')['generation']
        self.assertNotIn('1000 cents',self.readers.evidence(self.pid,'seed-0',self.generation)['text'])
        inputs=[{'name':name,'chunk_id':'seed-0','quote':quote,'value':value,'unit':unit} for name,quote,value,unit in [
            ('quantity','3 items',3,'count'),('unit_price_cents','1000 cents each',1000,'cents'),
            ('credit_cents','credit of 500 cents',500,'cents'),('shipping_cents','shipping fee of 200 cents',200,'cents')]]
        result=self.readers.calculate(self.pid,'order_total',inputs,'Order L91',self.generation)
        self.assertEqual(result['value'],2700)

if __name__=='__main__':unittest.main()

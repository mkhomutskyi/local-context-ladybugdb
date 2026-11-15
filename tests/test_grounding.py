"""Synthetic regression cases for source-bound inputs; no models or private data."""
import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from context_layer.grounding import calculate_from_sources,source_quote,render_calculation

class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.sources={
          'a':{'chunk_id':'a','document_id':'order','version':'v1','text':'Order B06 contains 3 items at 1273 cents each.'},
          'b':{'chunk_id':'b','document_id':'receipt','version':'v1','text':'Order B06 has one credit of 500 cents and one shipping fee of 219 cents.'},
          'x':{'chunk_id':'x','document_id':'other','version':'v1','text':'Unrelated order Q99 has a shipping fee of 219 cents.'},
          'd':{'chunk_id':'d','document_id':'order','version':'v1','text':'Order B06 starts on 2026-11-01, ends on 2026-11-06 and uses 5 days.'}}
        self.inputs=[
          {'name':'quantity','chunk_id':'a','quote':'3 items','value':3,'unit':'count'},
          {'name':'unit_price_cents','chunk_id':'a','quote':'1273 cents each','value':1273,'unit':'cents'},
          {'name':'credit_cents','chunk_id':'b','quote':'credit of 500 cents','value':500,'unit':'cents'},
          {'name':'shipping_cents','chunk_id':'b','quote':'shipping fee of 219 cents','value':219,'unit':'cents'}]
    def calculate(self,inputs=None):
        return calculate_from_sources('order_total',inputs or self.inputs,'B06',self.sources.__getitem__,lambda did:{'documents':[]})
    def test_exact_integer_total_and_source_preservation(self):
        result=self.calculate();self.assertEqual(result['value'],3538);self.assertEqual(result['unit'],'cents')
        self.assertEqual(len(result['inputs']),4);self.assertIn('3538 cents',render_calculation(result))
    def test_wrong_numeric_value_is_rejected_even_if_quote_and_source_id_exist(self):
        inputs=copy.deepcopy(self.inputs);inputs[1]['value']=1283
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_wrong_unit_is_rejected(self):
        inputs=copy.deepcopy(self.inputs);inputs[1]['unit']='count'
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_invented_quote_and_punctuation_do_not_count_as_answers(self):
        for quote in [',','Order B06 is overdue.','3 weeks']:
            with self.subTest(quote=quote),self.assertRaises(ValueError):source_quote({'chunk_id':'a','quote':quote},self.sources.__getitem__)
    def test_credit_and_shipping_cannot_be_swapped(self):
        inputs=copy.deepcopy(self.inputs);inputs[2]['name']='shipping_cents';inputs[3]['name']='credit_cents'
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_missing_fee_is_not_silently_zero(self):
        with self.assertRaises(ValueError):self.calculate(self.inputs[:-1])
    def test_zero_requires_written_evidence(self):
        inputs=copy.deepcopy(self.inputs);inputs[2]['value']=0
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_unrelated_document_is_not_a_valid_operand(self):
        inputs=copy.deepcopy(self.inputs);inputs[3].update(chunk_id='x',quote='shipping fee of 219 cents')
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_unknown_subject_is_rejected(self):
        with self.assertRaises(ValueError):calculate_from_sources('order_total',self.inputs,'Q99',self.sources.__getitem__,lambda did:{'documents':[]})
    def test_boolean_is_not_an_integer_operand(self):
        inputs=copy.deepcopy(self.inputs);inputs[0]['value']=True
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_dates_are_computed_from_source_dates(self):
        inputs=[{'name':'start','chunk_id':'d','quote':'2026-11-01','value':'2026-11-01','unit':'date'},
                {'name':'end','chunk_id':'d','quote':'2026-11-06','value':'2026-11-06','unit':'date'}]
        result=calculate_from_sources('days_between',inputs,'B06',self.sources.__getitem__,lambda did:{'documents':[]})
        self.assertEqual((result['value'],result['unit']),(5,'days'))
    def signed_sum(self,text,quote,value,unit='cents'):
        self.sources['a']['text']='Order B06 adjustment: '+text
        self.sources['b']['text']='Order B06 base: 100 '+('cents' if unit=='cents' else unit)
        inputs=[{'name':'adjustment','chunk_id':'a','quote':quote,'value':value,'unit':unit},
                {'name':'base','chunk_id':'b','quote':'100 '+('cents' if unit=='cents' else unit),'value':100,'unit':unit}]
        return calculate_from_sources('sum',inputs,'B06',self.sources.__getitem__,lambda did:{'documents':[]})
    def test_cropped_and_separated_money_signs_are_rejected(self):
        for text,quote in [('-500 cents','500 cents'),('- 500 cents','- 500 cents'),('−500 cents','500 cents'),('- $5.00','- $5.00'),('(500 cents)','(500 cents)')]:
            with self.subTest(text=text),self.assertRaises(ValueError):self.signed_sum(text,quote,500)
    def test_correct_negative_money_and_parentheses_are_supported(self):
        for text in ['-500 cents','- 500 cents','−500 cents','- $5.00','(500 cents)']:
            with self.subTest(text=text):self.assertEqual(self.signed_sum(text,text,-500)['value'],-400)
    def test_ambiguous_repeated_quote_requires_more_context(self):
        with self.assertRaises(ValueError):self.signed_sum('-500 cents and another amount of 500 cents','500 cents',500)
    def test_long_quote_does_not_confuse_shipping_with_unit_price(self):
        self.sources['a']['text']='Order B06: 3 items, unit price 1273 cents each; shipping 219 cents per order; credit 500 cents.'
        inputs=copy.deepcopy(self.inputs);inputs[1].update(quote='unit price 1273 cents each; shipping 219 cents per order',value=219)
        with self.assertRaises(ValueError):self.calculate(inputs)
    def test_valid_long_quote_with_order_number_is_not_rejected(self):
        inputs=copy.deepcopy(self.inputs);inputs[2]['quote']='Order B06 has one credit of 500 cents'
        self.assertEqual(self.calculate(inputs)['value'],3538)
    def test_cropped_negative_day_interval_is_rejected(self):
        with self.assertRaises(ValueError):self.signed_sum('-5 days','5 days',5,'days')
    def test_correct_negative_day_interval_is_supported(self):
        self.assertEqual(self.signed_sum('- 5 days','- 5 days',-5,'days')['value'],95)
    def test_malformed_comma_amount_is_rejected(self):
        with self.assertRaises(ValueError):self.signed_sum('1,2 cents','1,2 cents',12)
    def test_date_role_error_tells_model_exact_names(self):
        inputs=[{'name':'receipt date','chunk_id':'d','quote':'2026-11-01','value':'2026-11-01','unit':'date'},
                {'name':'statement date','chunk_id':'d','quote':'2026-11-06','value':'2026-11-06','unit':'date'}]
        with self.assertRaisesRegex(ValueError,'start, end'):calculate_from_sources('days_between',inputs,'B06',self.sources.__getitem__,lambda did:{'documents':[]})
    def test_dollar_amount_before_sentence_punctuation(self):
        self.assertEqual(self.signed_sum('adjustment $5.','adjustment $5',500)['value'],600)
    def test_quantity_before_sentence_punctuation(self):
        self.sources['a']['text']='Order B06 qty: 5.'
        self.sources['b']['text']='Order B06 extra 2 items.'
        inputs=[{'name':'quantity','chunk_id':'a','quote':'qty: 5','value':5,'unit':'count'},
                {'name':'extra','chunk_id':'b','quote':'2 items','value':2,'unit':'count'}]
        self.assertEqual(calculate_from_sources('sum',inputs,'B06',self.sources.__getitem__,lambda did:{'documents':[]})['value'],7)
    def test_day_range_is_not_a_negative_interval(self):
        with self.assertRaises(ValueError):self.signed_sum('7-10 days','-10 days',-10,'days')
    def test_negated_credit_cannot_be_cropped_into_active_credit(self):
        self.sources['b']['text']='Order B06 has no credit of 500 cents and shipping fee of 219 cents.'
        with self.assertRaisesRegex(ValueError,'negated|conditional'):self.calculate()
    def test_conditional_order_inputs_require_review(self):
        self.sources['a']['text']='Order B06: if 3 items at 1273 cents each are ordered, this estimate would apply.'
        with self.assertRaisesRegex(ValueError,'negated|conditional'):self.calculate()
    def test_other_order_in_same_chunk_cannot_supply_price(self):
        self.sources['a']['text']='Order B06 contains 3 items at 1273 cents each. Order Q99 has unit price 219 cents each.'
        inputs=copy.deepcopy(self.inputs);inputs[1].update(quote='Order Q99 has unit price 219 cents each',value=219)
        with self.assertRaisesRegex(ValueError,'different order'):self.calculate(inputs)
    def test_unspecified_dollar_and_euro_require_currency_review(self):
        self.sources['a']['text']='Order B06 fee $5 and extra 100 cents EUR.'
        inputs=[{'name':'fee','chunk_id':'a','quote':'fee $5','value':500,'unit':'cents'},
                {'name':'extra','chunk_id':'a','quote':'100 cents','value':100,'unit':'cents'}]
        with self.assertRaisesRegex(ValueError,'Currency'):calculate_from_sources('sum',inputs,'B06',self.sources.__getitem__,lambda did:{'documents':[]})
    def test_no_other_charges_does_not_negate_a_valid_credit(self):
        self.sources['b']['text']+=' No other charges.'
        inputs=copy.deepcopy(self.inputs);inputs[2]['quote']=self.sources['b']['text']
        self.assertEqual(self.calculate(inputs)['value'],3538)

if __name__=='__main__':unittest.main()

"""Native runtime: use installed packages and local extension files only."""
import os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LADYBUG_VERSION='0.22.1'
GRAPHIR_PROFILE='sqlite-vec-graphir-v1'

def driver_identity():
    import ladybug
    identity={'ladybug_version':ladybug.__version__}
    profile=getattr(ladybug,'__compatibility_profile__',None)
    if profile==GRAPHIR_PROFILE:
        identity['driver_profile']=profile
    elif profile is not None or ladybug.__version__!=LADYBUG_VERSION:
        raise RuntimeError('Expected Ladybug 0.22.1 or sqlite-vec-graphir-v1')
    return identity

def require_generation_driver(manifest):
    identity=driver_identity()
    if (manifest.get('ladybug_version')!=identity['ladybug_version']
            or manifest.get('driver_profile')!=identity.get('driver_profile')):
        raise ValueError('Active generation requires a different database driver')

def default_home():
    return Path(os.environ.get('LOCAL_CONTEXT_HOME',str(Path.home()/'.local/share/local-context'))).expanduser().resolve()

def extension_dir():
    value=os.environ.get('CONTEXT_EXTENSION_DIR')
    if not value:raise RuntimeError('Set CONTEXT_EXTENSION_DIR to the installed native Ladybug extension directory. No download is attempted.')
    return Path(value).expanduser().resolve()

def connect(path,read_only=False):
    import ladybug
    driver_identity()
    db=ladybug.Database(str(path),read_only=read_only,buffer_pool_size=268435456,max_num_threads=2)
    c=ladybug.Connection(db)
    try:
        for name in ('vector','fts'):
            base=extension_dir();p=base/f'lib{name}.lbug_extension'
            if not p.is_file():p=base/name/f'lib{name}.lbug_extension'
            if not p.is_file():raise RuntimeError('Offline Ladybug extension missing; no automatic download')
            c.execute("LOAD '"+p.as_posix().replace("'","''")+"'")
        return db,c
    except Exception:
        c.close();db.close();raise

def rows(result):return [dict(zip(result.get_column_names(),r)) for r in result.get_all()]

"""Corre os testes contra um PostgreSQL real e temporário.
Requer:  pip install pixeltable-pgserver psycopg2-binary
Uso:     python scripts/testar_postgresql.py
"""
import sys, tempfile, subprocess, os
import pixeltable_pgserver as pgserver
d = tempfile.mkdtemp()
s = pgserver.get_server(d)
uri = s.get_uri().replace("postgresql://", "postgresql+psycopg2://", 1)
env = dict(os.environ, TEST_PG_URI=uri)
r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short"] + sys.argv[1:], env=env, cwd=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
s.cleanup()
sys.exit(r.returncode)

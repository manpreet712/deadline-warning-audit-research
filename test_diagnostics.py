from pathlib import Path
import sys, unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
from diagnostics import stage, L, K

class Boundaries(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(stage(L,L,K,K),'joint')
    def test_first_failure(self):
        self.assertEqual(stage(L-1,L-1,K,K),'visibility')
        self.assertEqual(stage(L,L-1,K,K),'decision')
        self.assertEqual(stage(L,L,K-1,K-1),'probe')
        self.assertEqual(stage(L,L,K,K-1),'send')
    def test_absent(self):
        for i,label in enumerate(('visibility','decision','probe','send')):
            self.assertEqual(stage(*([L,L,K,K][:i]+[None]*(4-i))),label)
    def test_invalid_order(self):
        for args in ((L-1,L,K,K),(L,L,None,K),(L,L,K,K+1)):
            with self.assertRaises(ValueError):
                stage(*args)

if __name__=='__main__':
    unittest.main()

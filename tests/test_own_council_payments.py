import unittest
from unittest.mock import patch
from robo import jlsoft

class TestOwnCouncilPayments(unittest.TestCase):
    def test_own_cnpj_is_not_a_supplier_regardless_of_name(self):
        rows = {'49895378000190':['FOLHA DE RESCISOES', 7000, 3], '12345678000199':['OUTRO FORNECEDOR', 3000, 1], 'pf':['', 1000, 1]}
        with patch.object(jlsoft,'paid_at',return_value=rows), patch.object(jlsoft,'official_paid_at',return_value=11000), patch.object(jlsoft.time,'sleep'):
            data = jlsoft.gastos('2025-01-31')
        self.assertEqual(data['propria'],7000)
        self.assertEqual(data['pf'],1000)
        self.assertEqual(data['total'],11000)
        self.assertEqual([q[1] for q in data['quem']],['12345678000199'])

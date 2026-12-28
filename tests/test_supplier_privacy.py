import unittest
from robo.jlsoft import aggregate_paid

class TestSupplierPrivacy(unittest.TestCase):
    def test_personal_identifier_in_company_name_is_removed(self):
        def row(pk, name):
            return {'PKEMP': pk, 'NOMEEMPRESA': 'CAMARA MUNICIPAL DE JAHU', 'CPFFORMATADO': '12.345.678/0001-99', 'PAGO_ATE_A_DATA': '10,00', 'NOMEFOR': name}
        for name in ('EMPRESA TESTE 12345678901', 'EMPRESA TESTE 123.456.789-01'):
            with self.subTest(name=name):
                self.assertEqual(aggregate_paid([row('1', name)])['12345678000199'], ['EMPRESA TESTE', 1000, 1])

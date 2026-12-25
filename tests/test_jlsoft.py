import unittest
from robo.jlsoft import parse_proposal, resolve_author, cents, aggregate_paid, monthly_delta

class TestJLSoft(unittest.TestCase):
    def test_proposal(self):
        x = parse_proposal(['Projeto de Lei do Legislativo','107/ 2026','10/ 12/ 2026','Dani Rodrigueiro','Altera a Lei'],2026)
        self.assertEqual(x['numero'],'107/2026')
        self.assertEqual(x['data'],'2026-12-10')
    def test_bad_date(self):
        with self.assertRaises(ValueError): parse_proposal(['Projeto','1/2025','10/12/2025','A','E'],2026)
    def test_authorship(self):
        roster=[{'id':72,'nome':'Daniela Rodrigues','ap':'Dra. Dani Rodrigueiro','aliases':['Dani Rodrigueiro']},{'id':73,'nome':'Jefferson Matias Roda','ap':'Jefferson Roda','aliases':[]}]
        self.assertEqual(resolve_author('Dani Rodrigueiro',roster),[72])
        self.assertEqual(resolve_author('Jefferson Matias Roda',roster),[73])
        self.assertEqual(resolve_author('Mesa Diretora',roster),[])
        self.assertEqual(resolve_author('Jefferson',roster),[])
    def test_currency(self):
        self.assertEqual(cents('1.234,56'),123456)
        self.assertEqual(cents('3331'),333100)
        self.assertEqual(cents('-0,02'),-2)
    def test_aggregate(self):
        def row(pk,doc,pago,name='Fornecedor'):
            return {'PKEMP':pk,'NOMEEMPRESA':'CAMARA MUNICIPAL DE JAHU','CPFFORMATADO':doc,'PAGO_ATE_A_DATA':pago,'NOMEFOR':name}
        a=aggregate_paid([row('1','12.345.678/0001-99','10,00'),row('2','***12','5,00','Pessoa')])
        self.assertEqual(a['12345678000199'][1],1000)
        self.assertEqual(a['pf'][:2],['',500])
        self.assertNotIn('Pessoa',str(a))
        with self.assertRaises(ValueError): aggregate_paid([row('1','***12','5,00'),row('1','***12','5,00')])
        self.assertEqual(monthly_delta({'pf':['',700,2]},a)['pf'][1],200)

if __name__=='__main__': unittest.main()

import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError
from robo import jlsoft

class TestFinanceRetry(unittest.TestCase):
    def test_paid_at_recovers_after_http_500(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'[{"PKEMP":"1","NOMEEMPRESA":"CAMARA MUNICIPAL DE JAHU","CPFFORMATADO":"","PAGO_ATE_A_DATA":"25.00","NOMEFOR":""}]'
        failure = HTTPError(jlsoft.FINANCE, 500, 'Internal Server Error', {}, None)
        with patch.object(jlsoft, 'urlopen', side_effect=[failure,response]) as opened, patch.object(jlsoft.time, 'sleep'):
            actual = jlsoft.paid_at(2025,1,31)
        self.assertEqual(actual, {'pf':['',2500,1]})
        self.assertEqual(opened.call_count, 2)

    def test_persistent_500_is_not_accepted(self):
        failure = HTTPError(jlsoft.FINANCE, 500, 'Internal Server Error', {}, None)
        with patch.object(jlsoft, 'urlopen', side_effect=failure) as opened, patch.object(jlsoft.time, 'sleep'):
            with self.assertRaises(HTTPError): jlsoft.paid_at(2025,1,31)
        self.assertEqual(opened.call_count, 4)

    def test_timeout_then_success(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'[{"PKEMP":"1","NOMEEMPRESA":"CAMARA MUNICIPAL DE JAHU","CPFFORMATADO":"","PAGO_ATE_A_DATA":"25.00","NOMEFOR":""}]'
        failure = URLError(TimeoutError('timed out'))
        with patch.object(jlsoft, 'urlopen', side_effect=[failure,response]) as opened, patch.object(jlsoft.time, 'sleep'):
            actual = jlsoft.paid_at(2025,1,31)
        self.assertEqual(actual, {'pf':['',2500,1]})
        self.assertEqual(opened.call_count, 2)

    def test_persistent_timeout_is_not_accepted(self):
        failure = URLError(TimeoutError('timed out'))
        with patch.object(jlsoft, 'urlopen', side_effect=failure) as opened, patch.object(jlsoft.time, 'sleep'):
            with self.assertRaises(URLError): jlsoft.paid_at(2025,1,31)
        self.assertEqual(opened.call_count, 4)

    def test_403_is_not_retried(self):
        failure=HTTPError(jlsoft.FINANCE,403,'Forbidden',{},None)
        with patch.object(jlsoft,'urlopen',side_effect=failure) as opened, patch.object(jlsoft.time,'sleep'):
            with self.assertRaises(HTTPError): jlsoft.paid_at(2025,1,31)
        self.assertEqual(opened.call_count,1)

class TestFinanceOrder(unittest.TestCase):
    def test_financial_failure_without_previous_stops_early(self):
        from robo import atualizar
        with patch.dict(atualizar.CFG, {'fonte_legislativa':'jlsoft'}), patch.object(atualizar.sys, 'argv', ['atualizar.py']), patch.object(atualizar,'gastos',side_effect=RuntimeError('HTTP 500')), patch.object(atualizar,'gastos_anteriores',return_value=None), patch.object(atualizar,'coletar') as legislative:
            with self.assertRaises(RuntimeError): atualizar.coletar_montar()
        legislative.assert_not_called()

    def test_financial_failure_uses_previous_validated(self):
        from robo import atualizar
        previous={'ate':'2026-12','total':123,'desatualizado':True,'validado_em':'2026-12-30'}
        with patch.dict(atualizar.CFG, {'fonte_legislativa':'jlsoft'}), patch.object(atualizar.sys,'argv',['atualizar.py']), patch.object(atualizar,'gastos',side_effect=RuntimeError('timed out')), patch.object(atualizar,'gastos_anteriores',return_value=previous), patch.object(atualizar,'coletar',return_value={'raw':True}), patch.object(atualizar,'montar',return_value=({},{})):
            data, summary=atualizar.coletar_montar()
        self.assertEqual(data['gastos'],previous)
        self.assertEqual(summary['gastos_ate'],'2026-12')

    def test_financial_data_used_once(self):
        from robo import atualizar
        financial={'ate':'2026-12','total':123}
        order=[]
        with patch.dict(atualizar.CFG, {'fonte_legislativa':'jlsoft'}), patch.object(atualizar.sys,'argv',['atualizar.py']), patch.object(atualizar,'gastos',side_effect=lambda: (order.append('finance'), financial)[1]), patch.object(atualizar,'coletar',side_effect=lambda: (order.append('legis'), {'raw':True})[1]), patch.object(atualizar,'montar',return_value=({},{})):
            data, summary=atualizar.coletar_montar()
        self.assertEqual(order,['finance','legis'])
        self.assertEqual(data['gastos'],financial)
        self.assertEqual(summary['gastos_ate'],'2026-12')

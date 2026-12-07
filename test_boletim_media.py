from copy import deepcopy
from datetime import date
from decimal import Decimal
import tempfile
import unittest
from unittest.mock import Mock
import boletim_bimestral as b
import boletim_media as m


class AverageTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(numero_matricula='202600001', nome_aluno='TESTE', ano='2026', turma='A', notas=[
            dict(disciplina='ARTES', bimestre='2', nota='7'), dict(disciplina='ARTES', bimestre='3', nota='8')])

    def suggest(self, data=None, eligible=(1,), last=3):
        return m.sugerir(data or self.data, eligible, last, conferidas=True, hoje=date(2026, 12, 7))

    def test_mean_preview_idempotence_and_originals_intact(self):
        original = deepcopy(self.data)
        suggestions, warnings = self.suggest()
        self.assertEqual(suggestions[0]['nota'], '7.50')
        self.assertEqual(len(suggestions[0]['referencias']), 2)
        result = m.mesclar(self.data, suggestions)
        self.assertEqual(result, m.mesclar(result, suggestions))
        self.assertEqual(self.data, original)
        self.assertEqual(result['notas'], self.data['notas'])
        self.assertFalse(result['sugestoes_media'][0]['oficial'])
        with tempfile.TemporaryDirectory() as folder:
            saved = b.salvar(folder, '202600001', result, [])
            self.assertEqual(saved['sugestoes_media'], suggestions)

    def test_zero_is_a_source_and_existing_zero_not_overwritten(self):
        self.data['notas'][0]['nota'] = 0
        suggestions, _ = self.suggest(eligible=(1, 2))
        self.assertEqual([(s['bimestre'], s['nota']) for s in suggestions], [('1', '4.00')])

    def test_insufficient_or_no_sources(self):
        self.data['notas'] = self.data['notas'][:1]
        suggestions, warnings = self.suggest()
        self.assertFalse(suggestions)
        self.assertIn('insuficientes', warnings[0])
        self.data['notas'] = []
        with self.assertRaises(ValueError):
            self.suggest()

    def test_future_unreviewed_ambiguity_and_bad_grade_blocked(self):
        with self.assertRaises(ValueError): self.suggest(eligible=(4,))
        with self.assertRaises(ValueError): m.sugerir(self.data, [1], 3)
        for changes in ({'ano': '2027'}, {'pendencias_periodos': [{'nota': '8'}]},
                        {'notas': [dict(disciplina='ARTES', bimestre='2', nota='A')]}):
            with self.assertRaises(ValueError): self.suggest(dict(self.data, **changes))

    def test_scope_and_no_estimated_grades_as_sources_or_official(self):
        suggestions, _ = self.suggest()
        with self.assertRaises(ValueError): m.mesclar(dict(self.data, ano='2025'), suggestions)
        with self.assertRaises(ValueError): m.mesclar(dict(self.data, numero_matricula='202600002'), suggestions)
        data = deepcopy(self.data)
        data['notas'].append(suggestions[0])
        with self.assertRaises(ValueError): self.suggest(data)
        with self.assertRaises(ValueError): b.lancar(Mock(), '', data, 'A')
        self.data['notas'].append(dict(disciplina='CIÊNCIAS', bimestre='2', nota='2'))
        self.assertEqual(len(self.suggest()[0]), 1)

    def test_rounding_half_up(self):
        self.data['notas'][0]['nota'] = '7.00'
        self.data['notas'][1]['nota'] = '7.01'
        self.assertEqual(self.suggest()[0][0]['nota'], '7.01')

    def test_changing_destination_year_does_not_carry_other_year_simulations(self):
        suggestions, _ = self.suggest()
        result = m.mesclar(self.data, suggestions)
        changed = b.validar(result, '202600001', ano_selecionado='2025')
        self.assertEqual(changed['sugestoes_media'], [])
        self.assertEqual(m.mesclar(dict(result, ano='2025'), [])['sugestoes_media'], [])


if __name__ == '__main__':
    unittest.main()

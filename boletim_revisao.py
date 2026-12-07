"""Recover report-card JSON and keep review, persistence and submission consistent."""
from copy import deepcopy

import boletim_bimestral as b


BLOCKING = {'pendente', 'rejeitado'}


def _nota(item, *, conferir_cabecalho=False):
    if not isinstance(item, dict):
        raise ValueError('Registro não é um objeto JSON.')
    if item.get('origem') == 'media' or item.get('oficial') is False:
        raise ValueError('Nota estimada não pode ser importada como nota aferida.')
    disciplina = b.PADRAO_GEMUL.get(b._chave_disciplina(item.get('disciplina', '')))
    if not disciplina:
        raise ValueError('Disciplina desconhecida ou fora do padrão GEMUL.')
    nota = b.normalizar_nota(item.get('nota'))
    if not nota:
        return None
    periodo = b.normalizar_bimestre(item.get('bimestre'))
    if conferir_cabecalho and 'cabecalho_bimestre' in item:
        header = item.get('cabecalho_bimestre')
        # An empty required evidence field is an unresolved reading, not permission
        # to infer a column from a bare number. Legacy JSON without that field is
        # supported, as is an explicit textual period label in the period field.
        if not header and 'BIMESTRE' in b.normalizar(item.get('bimestre', '')):
            header = item['bimestre']
        try:
            cabecalho = b.normalizar_bimestre(header)
        except ValueError:
            raise ValueError('Cabeçalho do bimestre ausente ou ambíguo.') from None
        if cabecalho != periodo:
            raise ValueError('Bimestre diverge do cabeçalho explícito da coluna.')
    return dict(disciplina=disciplina, bimestre=periodo, nota=nota)


def importar_json(resultado):
    """Reprocess saved source data locally, retaining every record and its outcome."""
    source = resultado.get('extracao_original')
    if not isinstance(source, dict):
        source = {k: deepcopy(v) for k, v in resultado.items()
                  if k not in ('pendencias_periodos', 'registros_importacao')}
        source['notas'] = deepcopy(resultado.get('notas', [])) + deepcopy(resultado.get('pendencias_periodos', []))
    source = deepcopy(source)
    raw = source.get('notas', [])
    if not isinstance(raw, list):
        raw = [raw]
    resolucoes = deepcopy(resultado.get('resolucoes_importacao', {}))
    correcoes = deepcopy(resultado.get('correcoes_manuais', []))
    overrides = {}
    for item in correcoes:
        disciplina = b.PADRAO_GEMUL.get(b._chave_disciplina(item.get('disciplina', '')))
        if not disciplina:
            raise ValueError('Correção manual com disciplina inválida.')
        overrides[(disciplina, b.normalizar_bimestre(item.get('bimestre')))] = b.normalizar_nota(item.get('nota'))
    registros, grupos = [], {}
    for index, item in enumerate(raw, 1):
        registro = dict(id=str(index), original=deepcopy(item), status='', motivo='')
        registros.append(registro)
        resolucao = resolucoes.get(str(index))
        if resolucao and resolucao.get('acao') == 'descartar' and str(resolucao.get('motivo', '')).strip():
            registro.update(status='descartado', motivo='Descarte explícito: ' + resolucao['motivo'])
            continue
        try:
            nota = _nota(resolucao['nota'] if resolucao and resolucao.get('acao') == 'usar' else item,
                         conferir_cabecalho=not bool(resolucao))
            if nota is None:
                registro.update(status='vazio', motivo='Célula sem nota; lacuna preservada.')
                continue
            registro['normalizado'] = nota
            grupos.setdefault((nota['disciplina'], nota['bimestre']), []).append(registro)
        except ValueError as exc:
            motivo = str(exc)
            registro.update(status='pendente' if any(s in motivo.lower() for s in ('bimestre', 'cabeçalho'))
                            else 'rejeitado', motivo=motivo)
    notas = []
    for chave, grupo in grupos.items():
        valores = {b.Decimal(r['normalizado']['nota']) for r in grupo}
        if chave not in overrides and len(valores) > 1:
            for registro in grupo:
                registro.update(status='pendente', motivo='Notas duplicadas e conflitantes para a mesma célula.')
            continue
        for index, registro in enumerate(grupo):
            registro.update(status='corrigido' if chave in overrides else 'carregado' if not index else 'duplicado',
                            motivo='Correção manual preservada.' if chave in overrides else
                            'Nota carregada.' if not index else 'Duplicata equivalente consolidada, sem perder o original.')
        if chave not in overrides:
            notas.append(deepcopy(grupo[0]['normalizado']))
    for (disciplina, periodo), valor in overrides.items():
        if valor != '':
            notas.append(dict(disciplina=disciplina, bimestre=periodo, nota=valor))
    pendencias = [dict(r['original'] if isinstance(r['original'], dict) else {'registro': r['original']},
                       id=r['id'], motivo=r['motivo']) for r in registros if r['status'] in BLOCKING]
    return dict(resultado, notas=notas, extracao_original=source, registros_importacao=registros,
                pendencias_periodos=pendencias, importacao_versao=1, correcoes_manuais=correcoes,
                resolucoes_importacao=resolucoes, revisao_concluida=bool(resultado.get('revisao_concluida', False)))


def assinatura(notas):
    normalizadas = [_nota(n) for n in notas]
    return sorted((n['disciplina'], n['bimestre'], b.Decimal(n['nota'])) for n in normalizadas if n is not None)


def indicadores(resultado):
    registros = resultado.get('registros_importacao', [])
    return dict(extraidos=len(registros), carregados=len(resultado.get('notas', [])),
                rejeitados=sum(r['status'] in {'rejeitado', 'descartado'} for r in registros),
                impeditivas=sum(r['status'] in BLOCKING for r in registros))


def exigir_integridade(resultado, *, exigir_revisao=True):
    esperado = importar_json(resultado)
    if esperado['pendencias_periodos']:
        raise ValueError('Há pendências impeditivas (bimestres ambíguos ou registros rejeitados). Resolva cada registro.')
    if not esperado['notas']:
        raise ValueError('Nenhuma nota válida disponível. Reprocesse o JSON existente e resolva os registros indicados.')
    if assinatura(resultado.get('notas', [])) != assinatura(esperado['notas']):
        raise ValueError('Divergência entre JSON revisado e notas destinadas ao GEMUL.')
    if exigir_revisao and not resultado.get('revisao_concluida'):
        raise ValueError('Conclua a revisão obrigatória das notas antes de prosseguir.')


class RevisaoBoletim:
    def __init__(self, resultado):
        base = deepcopy(resultado)
        # Old caches have no manual-edit provenance. Preserve their populated
        # cells conservatively rather than overwriting potentially corrected grades.
        if not base.get('importacao_versao') and base.get('extracao_original'):
            correcoes = list(base.get('correcoes_manuais', []))
            for item in base.get('notas', []):
                try:
                    nota = _nota(item)
                    if nota:
                        correcoes.append(nota)
                except ValueError:
                    pass  # Its raw counterpart remains visible with a reason.
            base['correcoes_manuais'] = correcoes
        self.resultado = importar_json(base)
        self.resultado['revisao_concluida'] = False

    def linhas(self):
        linhas = b.linhas_conferencia(self.resultado['notas'])
        nomes = {linha[0] for linha in linhas}
        for registro in self.resultado['registros_importacao']:
            item = registro['original']
            nome = b.PADRAO_GEMUL.get(b._chave_disciplina(item.get('disciplina', ''))) if isinstance(item, dict) else None
            if nome and nome not in nomes:
                linhas.append([nome, '', '', '', ''])
                nomes.add(nome)
        return linhas

    def corrigir(self, disciplina, periodo, valor):
        nome = b.PADRAO_GEMUL.get(b._chave_disciplina(disciplina))
        if not nome:
            raise ValueError('Selecione uma disciplina padrão para a correção.')
        periodo, valor = b.normalizar_bimestre(periodo), b.normalizar_nota(valor)
        correcoes = [n for n in self.resultado['correcoes_manuais']
                     if (n['disciplina'], n['bimestre']) != (nome, periodo)]
        correcoes.append(dict(disciplina=nome, bimestre=periodo, nota=valor))
        self.resultado = importar_json(dict(self.resultado, correcoes_manuais=correcoes, revisao_concluida=False))

    def resolver(self, registro_id, *, nota=None, descarte=''):
        if str(registro_id) not in {r['id'] for r in self.resultado['registros_importacao']}:
            raise ValueError('Selecione um registro da importação.')
        if nota is not None:
            nota = _nota(nota)
            if nota is None:
                raise ValueError('Informe uma nota válida ou escolha o descarte explícito.')
            resolucao = dict(acao='usar', nota=nota)
        elif str(descarte).strip():
            resolucao = dict(acao='descartar', motivo=str(descarte).strip())
        else:
            raise ValueError('Informe o motivo do descarte.')
        resolucoes = dict(self.resultado['resolucoes_importacao'], **{str(registro_id): resolucao})
        self.resultado = importar_json(dict(self.resultado, resolucoes_importacao=resolucoes, revisao_concluida=False))

    def reprocessar(self, linhas=None):
        if linhas is not None:
            # Populated cells from an existing view are user data, even when that
            # view was initially built by a previous application version.
            for nota in b.notas_da_conferencia(linhas):
                self.corrigir(nota['disciplina'], nota['bimestre'], nota['nota'])
        self.resultado = importar_json(dict(self.resultado, revisao_concluida=False))

    def para_salvar(self, linhas, conferida=False):
        if assinatura(b.notas_da_conferencia(linhas)) != assinatura(self.resultado['notas']):
            raise ValueError('A tabela diverge das notas revisadas. Reprocesse o JSON existente antes de salvar.')
        snapshot = dict(deepcopy(self.resultado), revisao_concluida=bool(conferida))
        if conferida:
            exigir_integridade(snapshot)
        return snapshot

    def para_lancamento(self, linhas, conferida=False):
        resultado = self.para_salvar(linhas, conferida)
        exigir_integridade(resultado)
        return resultado

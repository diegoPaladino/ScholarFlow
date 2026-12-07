"""Deterministic, non-official report-card suggestions. No browser or AI access."""
from decimal import Decimal, ROUND_HALF_UP
from datetime import date


def sugerir(resultado, elegiveis, ultimo_encerrado, *, conferidas=False, hoje=None):
    from boletim_bimestral import validar, exigir_periodos_conferidos
    exigir_periodos_conferidos(resultado)
    if not conferidas:
        raise ValueError('Confira as notas originais antes de calcular sugestões.')
    hoje = hoje or date.today()
    ano = int(resultado['ano'])
    if ano > hoje.year or ultimo_encerrado not in range(1, 5):
        raise ValueError('Informe o último bimestre efetivamente encerrado; não use períodos futuros.')
    elegiveis = {int(b) for b in elegiveis}
    if not elegiveis or not elegiveis <= set(range(1, ultimo_encerrado + 1)):
        raise ValueError('Selecione somente bimestres elegíveis já encerrados.')
    validado = validar(resultado, resultado['numero_matricula'])
    grupos = {}
    calculadas = {(s['disciplina'], str(s['bimestre'])) for s in resultado.get('sugestoes_media', [])}
    for nota in validado['notas']:
        grupos.setdefault(nota['disciplina'], {})[int(nota['bimestre'])] = nota['nota']
    sugestoes, avisos = [], []
    for disciplina, notas in grupos.items():
        fontes = [{'bimestre': str(b), 'nota': n} for b, n in sorted(notas.items())
                  if b <= ultimo_encerrado and (disciplina, str(b)) not in calculadas]
        faltantes = sorted(elegiveis - notas.keys())
        if len(fontes) < 2:
            if faltantes:
                avisos.append(f'{disciplina}: dados insuficientes ({len(fontes)} notas; mínimo 2).')
            continue
        media = sum((Decimal(f['nota']) for f in fontes), Decimal(0)) / len(fontes)
        for bimestre in faltantes:
            sugestoes.append(dict(numero_matricula=validado['numero_matricula'], ano=validado['ano'],
                disciplina=disciplina, bimestre=str(bimestre), nota=format(media.quantize(
                    Decimal('0.01'), rounding=ROUND_HALF_UP), 'f'), referencias=fontes,
                metodo='media_aritmetica_decimal_half_up_2', origem='media', oficial=False))
    return sugestoes, avisos


def mesclar(resultado, sugestoes):
    """Keep simulations separate from official grades, scoped to this student/year."""
    existentes = {(s['disciplina'], s['bimestre']): s for s in resultado.get('sugestoes_media', [])
                  if (s.get('numero_matricula'), str(s.get('ano'))) ==
                  (resultado['numero_matricula'], resultado['ano'])}
    ocupadas = {(n['disciplina'], n['bimestre']) for n in resultado['notas']}
    for sugestao in sugestoes:
        if (sugestao['numero_matricula'], sugestao['ano']) != (resultado['numero_matricula'], resultado['ano']):
            raise ValueError('Sugestão pertence a outro aluno ou ano letivo.')
        chave = (sugestao['disciplina'], sugestao['bimestre'])
        if chave not in ocupadas:
            existentes[chave] = sugestao
    return dict(resultado, sugestoes_media=[s for k, s in existentes.items() if k not in ocupadas])


def abrir_previa(parent, resultado, salvar):
    import tkinter as tk
    from tkinter import ttk, messagebox
    janela = tk.Toplevel(parent)
    janela.title('Complementar notas pela média — simulação')
    janela.transient(parent)
    janela.grab_set()
    ttk.Label(janela, text='Sugestões não oficiais: ficam separadas das notas e não são enviadas ao GEMUL.').pack(padx=12, pady=8)
    controles = ttk.Frame(janela)
    controles.pack(fill='x', padx=12)
    ttk.Label(controles, text='Último bimestre encerrado (confira o calendário escolar):').pack(side='left')
    ultimo = tk.StringVar(value='')
    ttk.Combobox(controles, textvariable=ultimo, values=['1', '2', '3', '4'], state='readonly', width=5).pack(side='left')
    escolhas = {b: tk.BooleanVar(value=False) for b in range(1, 5)}
    termos = ttk.Frame(janela)
    termos.pack(fill='x', padx=12, pady=8)
    ttk.Label(termos, text='Bimestres elegíveis:').pack(side='left')
    for b, var in escolhas.items():
        ttk.Checkbutton(termos, text=f'{b}º', variable=var).pack(side='left')
    conferidas = tk.BooleanVar(value=False)
    ttk.Checkbutton(janela, text='Conferi no documento as notas de referência e os períodos encerrados.', variable=conferidas).pack(anchor='w', padx=12)
    tabela = ttk.Treeview(janela, columns=('d', 'b', 'r', 'm'), show='headings', selectmode='extended', height=12)
    for col, titulo, largura in [('d', 'Disciplina', 220), ('b', 'Bimestre ausente', 120),
                                ('r', 'Notas de referência', 260), ('m', 'Média sugerida', 120)]:
        tabela.heading(col, text=titulo)
        tabela.column(col, width=largura)
    tabela.tag_configure('simulacao', background='#fff0cc')
    tabela.pack(fill='both', expand=True, padx=12, pady=8)
    status = tk.StringVar(value='Selecione períodos encerrados e gere a prévia.')
    ttk.Label(janela, textvariable=status, wraplength=700).pack(fill='x', padx=12)
    itens = {}

    def gerar():
        tabela.delete(*tabela.get_children())
        itens.clear()
        try:
            sugestoes, avisos = sugerir(resultado, [b for b, v in escolhas.items() if v.get()],
                                       int(ultimo.get() or 0), conferidas=conferidas.get())
            for s in sugestoes:
                iid = tabela.insert('', 'end', values=(s['disciplina'], s['bimestre'],
                    '; '.join(f"{r['bimestre']}º: {r['nota']}" for r in s['referencias']), s['nota']), tags=('simulacao',))
                itens[iid] = s
            status.set(' '.join(avisos) or f'{len(sugestoes)} sugestões. Selecione as que deseja guardar.')
        except ValueError as exc:
            messagebox.showwarning('Média', str(exc), parent=janela)

    def confirmar():
        selecionadas = [itens[i] for i in tabela.selection()]
        if not selecionadas:
            return
        try:
            salvar(mesclar(resultado, selecionadas))
        except (ValueError, OSError) as exc:
            messagebox.showerror('Média', str(exc), parent=janela)
            return
        janela.destroy()

    # Changing eligibility invalidates the preview before it can be confirmed.
    def invalidar(*_args):
        tabela.delete(*tabela.get_children())
        itens.clear()
    for var in [ultimo, conferidas, *escolhas.values()]:
        var.trace_add('write', invalidar)
    botoes = ttk.Frame(janela)
    botoes.pack(fill='x', padx=12, pady=12)
    for texto, callback in [('Gerar prévia', gerar), ('Selecionar todas', lambda: tabela.selection_set(tabela.get_children())),
                            ('Desmarcar todas', lambda: tabela.selection_remove(tabela.selection())),
                            ('Confirmar sugestões', confirmar), ('Cancelar', janela.destroy)]:
        ttk.Button(botoes, text=texto, command=callback).pack(side='left', padx=3)
    parent.wait_window(janela)

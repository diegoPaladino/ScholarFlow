# ScholarFlow

AI-powered academic records extraction, validation, and browser automation.

ScholarFlow is a Windows desktop application for processing school records. It combines a Tkinter interface, document reading through the OpenAI API, structured JSON extraction, record normalization, and Playwright automation for a school management system.

## Capabilities

- Extract academic and civil document information with AI.
- Normalize academic records and compare them with local student registers.
- Assist with entering academic records through browser automation.
- Cache document processing locally.
- Read, review and enter bimonthly report cards in a separate input, keeping grades by student registration and year. In the report-card review window, use **Lançar notas do boletim** to submit all reviewed subjects for the current year. The destination class comes from the student's register; the workflow selects **Todas as Situações**, checks only the matching registration, and opens that student's grade form. Each subject is independently reopened after saving to verify persistence. Unspecified quarters, recovery and class-council entries are preserved. An interrupted run reports the subjects already confirmed and those still pending; repeating the run skips unchanged grades. Older report cards remain available for review but are not submitted as current-year grades.

Civil-document comparison highlights only mismatches, including missing fields. Its weighted matching score is normalized to 0–100%; a city with an optional state suffix is accepted when the register contains only the city. Confirmed historical grades and pending observation edits are reported separately.

Report cards may come from other school systems: the printed source registration is stored separately from the selected GEMUL registration. The student's name is still checked, and the browser workflow checks the destination registration before submitting. Only the standard GEMUL subjects are used for report cards; other subjects and subjects absent from the destination class are ignored without adding observations. Explicit aliases such as Arte → Artes are accepted, while Matemática Lúdica and Leitura e Fluência are not merged into standard subjects. Blank cells and dashes are omitted; numeric zero is retained. The AI reading instructions distinguish bimonthly NT/Nota columns from CH, CONS, MD, recovery and attendance columns.

The year selected in the main interface determines the report card's destination year, even if the document year is missing, unreadable or different. The selected year is captured before AI reading and used for validation and local storage. If the selection changes during reading or review, the user must review the destination again. GEMUL submission still checks its current-year restriction.

The current browser workflow is specific to the GEMUL school system and requires an authorized account. The interface is in Portuguese. This project does not train a machine learning model.

## Run on Windows

### Report-card periods, scanning and OCR review

Automatically discovered history files open the region selector when **Ler com IA** is requested. Discovery invalidates earlier document selections; cancelled or unconfirmed regions cannot use the history cache or start external reading.

Report-card periods are normalized by their explicit identifier: `2`, `2º`, `2° BIMESTRE` and `SEGUNDO BIMESTRE` all select the second column. The other three periods work equivalently. New OpenAI readings require canonical period identifiers and retain printed header evidence. Conflicting or ambiguous headers remain pending. Decimal commas and numeric zero are preserved; empty periods keep their positions.

Opening **Revisar boletim** locally reprocesses the saved extraction, including older caches whose notes were left in the pending list. **Reprocessar JSON existente** repeats that recovery without scanning or calling OpenAI. Previously populated cached cells and tracked manual corrections take precedence; new explicit deletions also survive reprocessing. The original JSON remains intact. The compact counter shows extracted records, valid loaded notes, rejected records and blocking issues. The records panel explains each result, including empty cells, equivalent duplicates, conflicting duplicates, unknown subjects and invalid values.

To correct a cell, choose its subject and period, enter the grade and click **Aplicar correção**. To resolve an ambiguous or rejected source record, select it in the JSON records panel, explicitly choose the intended subject, period and grade, and click **Associar registro à disciplina/bimestre informados**. A record may instead be explicitly discarded with a reason; its original remains in the audit data. Review the resulting table against the document, then check **Conferi todas as notas da tabela com o documento original**. The checkbox cannot import records, erase unresolved issues or bypass an empty/mismatched table. Editing or reprocessing requires renewed confirmation. **Lançar notas do boletim**, **Abrir disciplina no GEMUL** and average suggestions stay disabled until the import is consistent and reviewed. The same guards run before browser submission; saved grades must match both the reviewed table and the locally reconstructed source plus its recorded corrections. Partial report cards remain supported. No API call or browser submission is triggered by recovery or local saving.

In each document area, **Digitalizar...** acquires a PDF using the existing NAPS2/eSCL profile (300 DPI, A4, color, NAPS2 OCR disabled). Successful acquisition opens the existing OCR region selector automatically. Use **Rever regiões OCR** to change or remove selections. The selector supports rotation, zoom, scrollbars, previous-page navigation, skipping PDF pages and an explicit full-page option. Keep the student's identification, year and period headers inside the selected region. Confirm the contextual warning before accepting a crop. Closing or cancelling the selector blocks AI reading until regions are confirmed again. Confirming regions does not call the API; use the document's reading button separately. Source documents are preserved. Changed selections and rotations invalidate the history OCR cache.

Native **Simplex** uses `--source feeder`; **Duplex** and **Mesa** retain their existing sources. If native simplex fails while duplex works, **Configurar scanner** offers an optional **Simplex compatível** mode. It captures with duplex and retains pages 1, 3, 5… as fronts. The option starts disabled and requires an even page count and blank-page exclusion disabled in the NAPS2 profile. Check front/back order on synthetic sheets before operational use. There is no automatic retry or driver replacement. Scanner failures show the requested mode and exit code; console diagnostics are read transiently and never returned verbatim. Native simplex failure code 1 still requires device-level diagnosis; automated tests do not prove physical scanning works.

In **Revisar boletim**, **Complementar notas pela média** opens a simulation. First check the original grades, explicitly declare the last completed period and select eligible completed periods. **Gerar prévia** requires at least two valid reference grades per subject and shows their periods and values. Select suggestions individually or use **Selecionar todas** / **Desmarcar todas**, then confirm or cancel. Suggestions use Decimal arithmetic with two decimal places and ROUND_HALF_UP, and retain their references, method, student and year. They are highlighted separately, stored outside official grades and never submitted to GEMUL. Confirming suggestions does not initiate a launch. Future-period eligibility relies on the operator's explicit confirmation of the school calendar. Institutional authorization for official imputation has not been configured.

Use Python 3.10 or later with Tkinter installed. Dependencies are currently unpinned; validate them in your environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe main.py
```

For AI features, set `OPENAI_API_KEY` in the environment before starting the application. The code also supports `OPENAI_OCR_MODEL`. Configure secrets locally; do not commit them. AI document reading sends the selected document to the configured API.

Keep local student registers (`lista_alunos.csv` and `rel_aluno.csv`) beside `main.py` when required by the workflow. These files and document caches are excluded from Git.

## Checks

```powershell
python -m py_compile main.py
python verificar_navegacao.py
python verificar_observacoes.py
```

These checks cover isolated navigation and record observation behavior. They do not validate a live school-system session or an API request.

## Version control

Edit `main.py` instead of creating filenames with timestamps or version numbers. Other Python files can hold modules and checks. Use Git commits for change history and Git tags for releases.

Previous script copies are preserved locally in `archive/`, which is excluded from Git. Existing changelog entries retain their original filenames as historical references.

After the repository is connected, save changes with:

```powershell
git add .
git diff --cached --stat
git commit -m "Describe the change"
git push
```

Review staged files before committing. Keep student records, credentials, and local exports out of the repository.

## Daily student register refresh

At every startup, before the GEMUL credentials prompt, the application asks the user to click the screen location used to access the browser with WhatsApp open. After confirming the instructions, the next left click is saved locally in `whatsapp_posicao.json` as `x` and `y` screen coordinates, replacing the previous position. Escape or 120 seconds without a click cancels startup. The position is available through `whatsapp_posicao.carregar_posicao(base_dir)` for a future feature. No additional package is required on Windows.

Before the initial student lookup, ScholarFlow signs in and generates the current school year's student report. It includes all schooling courses, classes and student situations (including transferred students). AEE is not included. The report table is converted locally into UTF-8 CSV in `lista_alunos.csv` and `rel_aluno.csv`.

The selected columns include enrollment number, name, enrollment date, departure date, birth date, sex, birthplace, parents, situation, class, and cellular, commercial, residential and guardian phone numbers. Phone values are preserved as text, including multiple numbers in the same field; unavailable numbers remain empty. Older registers without these columns are refreshed on the next initial lookup even if already generated that day. Previous registers are backed up under `student_sync_backups/`. Invalid reports preserve the existing registers. A successful refresh is recorded for the current date in America/Sao_Paulo; a failed refresh can be retried using **ATUALIZAR ALUNOS**. Historical school years are not fetched by this routine.

Set `GEMUL_USERNAME` and `GEMUL_PASSWORD` in your local environment, or enter them in the login dialog. The live generated report layout still requires validation in an authenticated GEMUL session.

Additional isolated checks: `python -m unittest test_student_sync.py`.

Before each history or bimonthly-grade submission, ScholarFlow requests the history page again to check the GEMUL session on the server. Expired sessions are authenticated again using the existing credential flow. A logout detected during submission allows one recovery and resumption attempt; other errors stop the operation. Resumption uses the existing history/grade checks to avoid duplicate headers and to verify saved grades. Cancelling authentication stops the operation.

A foreground window displays submission progress and keeps the result visible until closed, including interruptions and existing-record notices. Checks: `python -m unittest test_sessao_gemul test_workflow_guards test_credenciais_login test_boletim_bimestral -q`.

Manual file selection for histories, identity documents and report cards always starts in the Windows Pictures folder (including redirected locations). The image area selector supports 90-degree rotation in either direction. Rotation clears the previous crop; the selected rotation is applied before cropping and OCR without modifying the source file. OCR cache keys include the rotation and crop. Checks: `python -m unittest test_orientacao_ocr -q`.

## Opções de operação e desenvolvimento

- **Duplicação:** antes de incluir, o programa consulta a lista atual do GEMUL. Se já existir registro para o mesmo ano, série e escola, informa que o lançamento já está cadastrado e encerra a operação sem incluir disciplinas ou outro cabeçalho. Não retoma automaticamente registros parcialmente preenchidos.
- **Deve histórico:** o status é salvo por matrícula e bloqueia novos lançamentos enquanto estiver marcado. Após a regularização do documento, desmarque essa opção.
- **Iniciar Protocolo de Cobrança de Histórico:** área exclusiva com um botão que abre o texto e a escolha dos telefones da base diária para a matrícula consultada. Reúne celular, comercial, residencial e responsável, trata DDD e código 55 e elimina duplicados. Ao escolher, clica na posição capturada no início, abre uma aba com Ctrl+T, cola o link wa.me e abre o endereço. O texto fica no clipboard para Ctrl+V; o envio é manual. O botão fica cinza após abrir o link, com marca persistida por matrícula e número em `cobranca_contatos_utilizados.json`. Essa marca indica link utilizado, sem confirmar entrega da mensagem. Telefones sem DDD válido ficam fora da seleção. O texto usa sempre a escola solicitante padrão, mesmo que o formulário informe a escola anterior.
- **Carga horária:** conta os dias letivos desde o primeiro dia do calendário escolar até a transferência, incluindo essa data quando for letiva. A data de entrada do aluno não altera a contagem. Multiplica por 4 horas para agrupamentos ou 5 horas para o ensino fundamental. O calendário de 2026 foi transcrito do PDF da SME de Aparecida de Goiânia fornecido pelo usuário; o de 2024 foi preservado para registros daquele ano. Transferências em anos sem calendário cadastrado exigem carga horária manual, sem reaproveitar datas de outro ano.
- **Lembrar credenciais neste Windows:** opção na janela de login. Após o acesso, memoriza usuário e senha em `gemul_credenciais.dpapi`, protegidos pela DPAPI do Windows para o usuário atual. O login também é reconhecido quando o GEMUL abre primeiro a seleção de escola. Nos próximos acessos, as credenciais salvas são reutilizadas sem diálogo; se o GEMUL recusar o acesso, o diálogo reaparece para correção. Use **Esquecer credenciais GEMUL** na interface para apagar o armazenamento local e informar outras credenciais no próximo acesso. Credenciais e cobranças locais são ignoradas pelo Git.
- **Log:** `HistoricoAutomatizado.log` contém etapas, horários, URLs, seleção de registros e erros. As credenciais não são registradas. O log pode conter dados de alunos.

Verificação: `python -m unittest test_student_sync test_interface_fixes test_workflow_guards -q`.

### Calendário de 2026

Fonte: `C:\Users\Public\Calendario Escolar 2026.pdf`, calendário da Secretaria de Educação de Aparecida de Goiânia, aprovado em 17/11/2025 pela Resolução CME nº 109/2025. Os dias estão incorporados ao programa; não é necessário manter o PDF nesse caminho para executar.

Totais de janeiro a dezembro: **10, 18, 22, 18, 19, 21, 1, 21, 21, 17, 19 e 14**, somando **201 dias** (108 no primeiro semestre e 93 no segundo). A contagem começa em **19/01**, início do ano letivo e planejamento coletivo. Inclui os dias de planejamento, acolhimento, conselhos e avaliação institucional que compõem esses totais oficiais; inclui os sábados 07/02 e 13/06. Exclui feriados, recessos e férias conforme as marcações do documento.

Exemplo: até **09/10/2026**, são **158 dias**, ou **790 horas** no ensino fundamental e **632 horas** nos agrupamentos. Para o ano completo de 2026 em Aparecida de Goiânia, o cálculo resulta em **1.005 horas** e **804 horas**, respectivamente. Cargas salvas no formulário são recalculadas ao carregar esses dados.

### Diagnosing student refresh failures

Use **ATUALIZAR ALUNOS** to force a complete report refresh even on a day already marked successful. Registers created before phone collection are automatically treated as outdated; resetting the date or deleting CSVs is unnecessary. Failed refreshes preserve the previous registers and remain eligible for retry. The log records the failing stage, report URL, error type and traceback. Invalid report errors identify missing columns without logging student rows.

Phone report headers accept full, short and abbreviated labels (for example, `Telefone Celular`, `Celular` and `Tel. Celular`). Checkbox selection is verified before submission. If parsing fails, the log includes the recognizable header labels for layout diagnosis, without student rows. Missing phone columns still reject the report and preserve the previous base.

### Student transfer confirmation

For first through fifth grade, the new GEMUL discipline table is filled with Artes, Ciências, Cultura de Inovação e Tecnologias, Educação Física, Ensino Religioso, Geografia, História, Língua Portuguesa and Matemática. New rows use `Cursando`, with CH and Média blank; the annual total remains in `txtCHTotal` on the history header. Existing subjects are preserved. Past-year rows already marked `Cursando` stop the operation with a request for manual correction in GEMUL, without resending saved rows. Repeating a launch for an existing header adds only missing subjects, without creating another header. Each save must return a valid ID, and the application reloads the page to confirm the saved rows before reporting completion.

Only `ATIVO` triggers the student situation check before history entry or request protocol. Other situations, including `TRANSFERENCIA INTERNA`, `CANCELADO`, `DESISTENTE`, `FALECIDO` and `TRANSFERIDO`, proceed normally. For `ATIVO`, the user can continue explicitly, cancel, or open GEMUL to review the situation. **Conferir novamente** refreshes the register; **Continuar mesmo assim** permits proceeding while still active. Confirmation is scoped to the selected enrollment and name. The software does not change the situation itself.

### Literacy cycle observations

Under the rule and text supplied by the user, Aparecida de Goiania histories retain Resolution 011/2019, with its full text on the first citation per student in the session and the short reference thereafter. Other existing historical norms are retained. For first and second grade from 2026 onward, observations also include Resolution CME 16/2026, dated 20 February 2026, on numerical grades in the literacy cycle. For these grades and years, the automatically generated descriptive-assessment and PE-only grade wording is removed. Earlier years and other municipalities keep their previous assessment rules.

Checks: `python -m unittest test_student_transfer test_resolucoes_observacoes test_workflow_guards test_student_sync test_cobranca_historico test_interface_fixes -q`.

The sentence `Aluno(a) apto(a) a dar continuidade aos estudos no (...)` is placed at the end of the year observation, after resolutions and manual complementary notes, with repeated identical copies removed.

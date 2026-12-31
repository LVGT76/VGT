# Revisão do plano (Fases 1 a 4) contra os diplomas

Fontes lidas: DE 683/25 (Diário da República de 22-08-2025), DP 71/25 (20-03-2025), DP 312/18 (21-12-2018) e a proposta antiga de regras de validação de sistemas.

## Confirmado
| Ponto do plano | Fonte |
|---|---|
| Imposto de cada linha arredondado por excesso (23,144 → 23,15; 0,001844 → 0,01; 5,9999999 → 6,00) | DE 683/25, campo `taxContribution` |
| Máximo de 30 documentos por chamada | DE 683/25, `registarFactura` |
| Formato `documentNo`: tipo, espaço, série, "/", número sequencial; 8 a 60 caracteres | DE 683/25 |
| Estados N, S, A, R, C; motivo de anulação I ou N | DE 683/25 |
| Assinatura JWS do documento e do software (RS256) | DE 683/25 |
| Emitir até ao 5.º dia útil; conteúdo da factura (Art. 10.º); nota de crédito com motivo | DP 71/25, Art. 8.º e 10.º |
| Só software validado nos regimes Geral e Simplificado | DP 71/25, Art. 7.º n.º 1 |
| Bloqueio da emissão após 60 dias sem comunicar; produtores comunicam a cada 2 meses | DP 71/25, Art. 17.º n.ºs 4 e 5 |
| Ficheiro SAF-T de facturação mensal, até ao último dia do mês seguinte | DP 312/18, Art. 3.º |
| Produtor com residência ou representação em Angola; autenticação de utilizadores; sem função que altere dados fiscais sem deixar rasto | DP 312/18, Art. 7.º |

## Diferenças em relação ao plano
1. **As séries não são «geradas pela AGT».** O software pede a criação (`solicitarSerie`) com um código seu: 3 a 60 caracteres alfanuméricos, contendo o ano (2 ou 4 dígitos). Entre 1 de Janeiro e 15 de Dezembro só se criam séries do ano em curso; **a partir de 16 de Dezembro também do ano seguinte** (ou seja, séries de 2027 só a partir de amanhã). Implementado em `series.py`, com `series_year` e `first_document_number` no esquema.
2. **Mais tipos de documento** do que os do plano: FA, FT, FR, FG, AC, AR, TV, RC, RG, RE, ND, NC, AF, RP, RA, CS, LD.
3. **Zeros à esquerda no número:** o diploma não os exige nem proíbe. Mantive 6 dígitos, configurável (`NUMBER_PADDING`).
4. **Anulação:** o plano diz «apenas nota de crédito». O DP 71/25 (Art. 8.º n.ºs 8 e 9) permite anular no software, com motivo I ou N, em certos casos.
5. **Impressão:** primeira impressão com a menção «original»; reimpressão com «2.ª via, em conformidade com a original» (DP 71/25, Art. 7.º n.ºs 4 e 5). Emissão em triplicado.
6. **Contingência:** menção «emitido em contingência, pendente de autorização» e aviso imediato à AGT (Art. 18.º). Há `in_contingency` no esquema; falta a lógica.
7. **QR Code:** modelo 2, versão 4, correcção M, modo byte, UTF-8, PNG 350x350. O URL codificado é `https://portaldocontribuinte.minfin.gov.ao/consultar-fe?documentNo=` seguido do número, com espaços como `%20` (`agt.py`). O nome exacto do parâmetro deve ser confirmado em homologação.

## Erros do plano já corrigidos
- A função SQL da Fase 3 usava uma coluna inexistente (`updated_at`).
- `documents.document_no` era único no sistema todo; passou a único por empresa.
- `ON DELETE CASCADE` e `updated_at` contradiziam a imutabilidade; há agora triggers que bloqueiam alterações e remoções.
- A factura só guardava `customer_id`; passou a guardar cópia do NIF, nome e morada.
- Faltavam versão da chave, ligação da nota de crédito ao original e NIF 999999999 por omissão.
- `FOR UPDATE` + `UPDATE` substituído por um único `UPDATE ... RETURNING`.

## Ainda não confirmado
- Arredondamento do **valor líquido** da linha (o diploma só fixa o do imposto). Uso o comercial (meio para cima).
- Parâmetro exacto do QR e versão do XSD do SAF-T (AO).
- Regra de cálculo do total do documento e da retenção: confirmar nos exemplos de homologação.

## Assinaturas e JSON (`crypto.py`, `payload.py`)
Implementado: hash em cadeia (RSA, SHA-1, Base64, texto `data;entrada;número;total;hash anterior`, 4 caracteres para impressão), JWS RS256 do documento e do software, pedido `registarFactura` completo (campos e obrigatoriedades do DE 683/25), notas de crédito com `referenceInfo`, retenções e isenções.

Pressupostos que o diploma não fecha e que **têm de ser confirmados em homologação**:
1. **Formato do JWS.** O diploma diz «tamanho 256» para `jwsDocumentSignature`, o que não corresponde a um JWS compacto (mais longo). Usei o JWS compacto padrão. Se a AGT quiser só a assinatura em Base64, muda-se numa função (`jws_sign`).
2. **`debitAmount` ou `creditAmount`.** Usei a convenção do SAF-T: vendas a crédito, notas de crédito a débito. O diploma só diz que apenas um pode estar preenchido.
3. **`companyName`** é o nome do emitente («denominação do contribuinte»), não do cliente.
4. **Hash clássico:** o texto das regras (SHA-1, 1024 bits, posições 1, 11, 21, 31) vem de uma proposta antiga. No modelo electrónico a assinatura oficial é a JWS; confirmar se o hash ainda é exigido no documento impresso.
5. O código do imposto (`NOR`, `INT`, `RED`, `ISE`, `OUT`) vem do produto; por omissão `NOR` ou `ISE`. A tabela de motivos de isenção (M00 etc.) está no diploma e ainda não foi carregada.

## Taxas e isenções (`rates.py`)
- IVA: 14% geral, 7% (regime simplificado e hotelaria/restauração), 5% (bens alimentares de amplo consumo e insumos agrícolas), 1% só na Província de Cabinda (`taxCountryRegion = "AO-CAB"`). Qualquer outra taxa é recusada.
- Retenção na fonte de Imposto Industrial sobre serviços: 6,5% (geral) ou 15% (certos serviços de entidades sem sede nem estabelecimento estável em Angola). Só incide sobre linhas de serviço.
- Códigos de isenção de IVA: Tabela 4 do DE 683/25 (M10 a M24, M30 a M38, M80 a M86, M90 a M93, M00 simplificado, M02 não sujeição, M04 exclusão). Lida por OCR de um PDF digitalizado: conferir com o original.
- A CONFIRMAR: a que taxa corresponde cada `taxCode` (NOR, INT, RED, OUT). Usei 14=NOR, 7=INT, 5=RED, 1=OUT.
- A CONFIRMAR: se as vendas do regime simplificado (7%) levam a menção M00 ou apenas a taxa.
- A decidir: o 1% de Cabinda tem excepções (bens do anexo III pagam 14%). O código não conhece esse anexo; a escolha da taxa fica por produto.

## Servidor e interface (`app.py`, `service.py`, `static/index.html`)
Instalação, login com sessões, utilizadores (administrador e operador), clientes, produtos, séries, emissão de FT, FR e NC, impressão com original e 2.ª via, QR Code, auditoria e fila de pedidos `registarFactura` em lotes de 30 (`/api/agt/pending`). Base SQLite por omissão (triggers que impedem alterar e apagar documentos); PostgreSQL com o `schema.sql`.

Achados:
- **QR Code:** o diploma pede a versão 4 (33x33), mas o URL de consulta não cabe nela (capacidade de 62 caracteres em nível M; o URL tem mais de 70). O código usa a menor versão que comporta o URL (a 6). Confirmar com a AGT.
- Os documentos saem sempre com o aviso «sem validade fiscal» até `SOFTWARE_VALIDATION_NUMBER` ser preenchido.
- A chave do emitente é gerada localmente (desenvolvimento). Em produção deve ser a que a AGT disponibiliza no portal do contribuinte, e as chaves privadas devem ficar cifradas ou num cofre.
- A série é criada localmente; o botão «Pedir à AGT» chama `solicitarSerie` (só testado com simulador).
- O token de sessão fica no `sessionStorage` do navegador e expira em 12 horas.

## Recibos, contingência, PDF, SAF-T e cliente AGT (fase 2)
**Recibos (RC)** — `service.issue_receipt`: só sobre FT (a FR já está paga); valor ≤ saldo (bruto − notas de crédito − recibos); sem linhas, com `paymentReceipt.sourceDocuments` (valor líquido em `creditAmount`). Repartição líquido/IVA: no pagamento final usa-se o que resta (os recibos somam exactamente a factura); nos parciais é proporcional. **Regra por confirmar com a AGT** (incluindo se `creditAmount` é líquido e o campo certo para facturas). A retenção é repartida proporcionalmente. Meio de pagamento fica guardado em `reason`.

**Contingência** — liga/desliga por empresa; documentos emitidos nesse período ficam com `in_contingency=1` (imutável) e a menção «Emitido em contingência, pendente de autorização» (HTML e PDF). O aviso imediato à AGT (art. 18.º n.º 4) é feito pelo utilizador fora do programa; o programa só regista que foi feito.

**Bloqueio aos 60 dias** (DP 71/25, art. 17.º n.º 5) — implementado, mas **desligado por omissão** (`ENFORCE_AGT_BLOCK=1` liga). Conta os dias desde a última resposta da AGT (ou desde a criação da empresa). Só deve ligar-se quando o cliente AGT funcionar num ambiente real, senão bloqueia toda a gente. Também há aviso de documentos por enviar há mais de 24 h (penalização «P»).

**PDF** (`pdf.py`, reportlab) — mesmas menções que o HTML: original / 2.ª via, hash, QR, aviso de sem validade, contingência. Cada PDF conta como impressão.

**SAF-T (AO)** (`saft.py`) — Header, MasterFiles (Customer, Product, TaxTable), SalesInvoices (FT, FR, NC) e Payments (RC), por mês. **NÃO VALIDADO contra o XSD**: a estrutura segue o SAF-T padrão e os nomes dos elementos, a versão (`1.01_01`), `ProductCompanyTaxID` e o `PaymentMechanism` (fixo «OU») são suposições. O OCR dos diplomas não permitiu confirmar os nomes. Não entregar à AGT sem o validar.

**Cliente AGT** (`agt_client.py`) — `registarFactura` em lotes de 30, `obterEstado` (V→VALID, I→INVALID, P→PENALTY; códigos 7 e 8 = tentar depois; 9 = cancelado, volta a ser enviável) e `solicitarSerie`. **Nunca foi testado contra a AGT.** Faltam o URL base, a autenticação e os caminhos reais (`PATHS`), o formato exacto do `submissionId` e do JWS (o diploma indica 256 caracteres, incompatível com um JWS compacto). Os testes usam um simulador escrito por nós, que apenas prova que o cliente cumpre o que *nós* lemos no diploma. Se um lote falhar a meio, o que já foi enviado fica registado (evita duplicados).

## Fase 3: acrescentos de 17-12
- **Notas de débito (ND):** sobre uma FT/FR, mesmo cliente, linhas de produtos. Têm saldo e podem receber recibo.
- **Nota de crédito:** passa a exigir «anulação» ou «rectificação» (DP 71/25, art. 8.º n.º 5), que vai no início do motivo (máx. 60 caracteres no total), e a impressão leva a linha para a ciência do adquirente (n.º 6). A prova em si recolhe-se em papel/email.
- **Anulação no software (art. 8.º n.º 8-9):** só para documentos **não entregues ao adquirente**, sem notas nem recibos, só administrador, uma única vez (trigger na base de dados). O documento não é alterado: fica marcado (`annulled_*`). O n.º 8 (rectificação de requisitos do art. 10.º n.º 1 a)) não está modelado porque a alínea não foi confirmada. **Por confirmar: como a AGT recebe uma anulação;** hoje o documento já enviado não é reenviado.
- **Chaves cifradas em repouso:** com `FACT_KEY_PASSPHRASE` as chaves do produtor (ficheiros) e das empresas (base de dados) ficam cifradas (PKCS#8, AES-256) e só se decifram em memória. Chaves antigas em claro são cifradas no arranque. Perder a palavra-passe = perder as chaves. A palavra-passe tem de ficar fora da base de dados e das cópias. Não substitui um cofre/HSM em produção.
- **Cópias de segurança:** `/api/backup` (administrador principal) e `python -m facturacao.backup make|restore`. SQLite apenas (PostgreSQL: pg_dump). A cópia não é automática: tem de ser agendada por quem instala.
- **Utilizadores:** listar, criar, activar/desactivar (termina as sessões), redefinir palavra-passe (administrador) ou alterar a própria (exige a actual). Não se pode desactivar a própria conta nem o último administrador.
- **Várias empresas na mesma instalação:** o administrador da primeira empresa cria as outras; tudo é separado por empresa (testado: nenhuma vê dados das outras). O nome de utilizador é único em toda a instalação. Ainda não há isolamento a nível de base de dados (é por código), nem cópia por empresa.
- **Serviços AGT de consulta:** `listarFacturas`, `consultarFactura`, `listarSeries`. O texto lido por OCR é ambíguo quanto aos campos assinados (`listarSeries` em particular). Não foi implementado `validarDocumento` (é do lado do adquirente).

## Facturação electrónica: o que as fontes públicas dizem (consultado em 17-12-2026)
Fontes de terceiros (EY Angola, Ábaco, Kacennu, Marcas em Acção); a documentação técnica da AGT (quiosqueagt.minfin.gov.ao) só carrega com JavaScript e não foi lida. **Confirmar tudo em agt.minfin.gov.ao.**
- Base: Decreto Presidencial 71/25, de 20 de Março. Obrigatória desde 1-1-2026 para Grandes Contribuintes e fornecedores do Estado; **a partir de 1-1-2027 para os Regimes Geral e Simplificado do IVA**; o Regime de Exclusão pode aderir voluntariamente. Houve adiamentos anteriores (22-9-2025 para 1-10-2025).
- Só pode usar-se software que conste da **lista de sistemas certificados** da AGT (comunicado de 1-10-2026). Os certificados têm o formato «FE/xxx/AGT/2026».
- **Não foi possível apurar o processo de certificação para produtores** (requisitos, prazos, ambiente de homologação, URL da API). Pedir à AGT: Central de Apoio ao Contribuinte, +244 923 16 70 10.
- Outros produtos certificados usam JWS RS256 sobre TLS e séries pedidas por tipo e ano, o que é coerente com o que o DE 683/25 descreve.

## Fase 4: PostgreSQL, envio automático, adiantamentos e facturas globais
- **PostgreSQL:** a suite completa corre também contra um PostgreSQL 16 real (`python scripts/testar_postgresql.py`): 94 testes passam, 1 não se aplica (a cópia automática é só para SQLite; em PostgreSQL usa-se `pg_dump`). Isto apanhou erros que o SQLite escondia. `create_all` cria tabelas e triggers de imutabilidade no PostgreSQL, e o `schema.sql` passa a ser **gerado** do código (`python -m facturacao.db > schema.sql`) e foi executado num servidor real. Ligação: `DATABASE_URL=postgresql+psycopg2://utilizador:senha@servidor/base`.
- **Concorrência:** 6 fios a emitir 48 facturas em simultâneo na mesma série dão números únicos e sem buracos, e a cadeia de hash fica íntegra, em PostgreSQL e em SQLite (ficheiro). Não é teste de carga (não mede desempenho com milhares de utilizadores).
- **Envio automático** (`autosend.py`): com `AGT_AUTO_SECONDS=60` uma tarefa de fundo envia pendentes e consulta resultados; em falha espera cada vez mais (×2 por falha, máximo 1 hora). A interface avisa quando há documentos pendentes há mais de 20 h (penalização às 24 h). Só testado com simulador. É por processo: se correr vários processos do servidor, só um deve ter o envio automático ligado.
- **Factura de adiantamento (FA):** como uma factura, recebe recibo e regulariza-se por nota de crédito (DP 71/25, art. 8.º n.º 10).
- **Factura global (FG):** exige período com periodicidade máxima mensal e identificação dos documentos de suporte (art. 8.º n.º 2); avisa se emitida depois do 5.º dia útil (n.º 3). **O cálculo dos dias úteis não conhece feriados**, e os documentos de suporte ficam em texto (não são anexados). O aviso não bloqueia a emissão.
- Não implementados: AC e AR (avisos de cobrança), TV (talão de venda), guias de transporte e proformas.

## SAF-T (AO): o que se aprendeu com um ficheiro real (18-12)
O utilizador forneceu um SAF-T (AO) de um programa certificado (um cliente da CONTAGEC; os dados do cliente **não** foram copiados para o projecto; só a ordem dos elementos, em `tests/fixtures/saft_ao_estrutura.json`).
- Namespace `urn:OECD:StandardAuditFile-Tax:AO_1.01_01`, versão `1.01_01`, UTF-8, indentação de 2 espaços.
- Hash de 172 caracteres (modelo clássico RSA de 1024 bits) e `HashControl` = caracteres 1, 11, 21 e 31: **confirma a regra do `crypto.py`**. Isto significa que o SAF-T continua a usar o hash clássico, ao lado do JWS da facturação electrónica.
- Datas e horas **sem fuso horário** (`2026-11-02T09:19:37`); o gerador antigo emitia `+01:00`.
- `ProductCompanyTaxID` é o NIF do **produtor** do software e `ProductID` tem a forma «Produto/Produtor». Passam a vir de `SOFTWARE_PRODUCER_NIF` e `SOFTWARE_PRODUCER_NAME`.
- Clientes com `CustomerID` sequencial (1, 2...) e `AccountID` 0; produtos com `ProductGroup`; `TaxTableEntry` com `TaxExpirationDate`; linhas com `SettlementAmount`; facturas com `MovementStartTime`/`MovementEndTime`; secção `WorkingDocuments` sempre presente, mesmo vazia; sem `Payments` quando não há recibos.
- Montante com 2 decimais em todos os campos (quantidade, preço, taxa). `FT` e `FR` têm séries separadas (`FR 2026/406`, `FT 2026/32`).
- Texto de `TaxExemptionReason` para M02 («Transmissão de bens e serviço não sujeita») coincide com o da tabela do diploma. O programa de referência usa `NS` como código de isenção; nós usamos `M02`. **Por confirmar com a AGT qual vale.**
- O que o ficheiro **não** mostra (e continua por confirmar): recibos, retenção na fonte, notas de crédito, IVA a 14%, `ProductSerialNumber` (o de referência preenche-o com valores fictícios), `Settlement/PaymentTerms` (idem), morada com `PostalCode`/`Province`, `CompanyID` (o de referência põe o nº de validação).
- O XSD continua a faltar. Um ficheiro real aceite pela AGT dá muito mais confiança do que o que havia, mas não substitui a validação.

## Testado
126 testes (`pytest`), todos a passar em SQLite e em PostgreSQL 16 real (ver `scripts/testar_postgresql.py`). A interface foi percorrida num navegador real (Playwright) incluindo recibo, contingência, PDF, SAF-T, Caixa com talão térmico, documentos de trabalho, relatórios, importação, painel e edição de dados, sem erros de JavaScript. Nada foi testado no Windows real nem contra a AGT real (só simuladores).

## Falta fazer
Ligar à AGT real (URL, credenciais, formato do JWS), validar o SAF-T contra o XSD, definir com a AGT como se comunica uma anulação, outros tipos de documento (guias de transporte, adiantamentos, facturas globais), isolamento por empresa na base de dados, teste de carga e em PostgreSQL, cofre/HSM para as chaves, cópias automáticas e revisão jurídica das regras marcadas «por confirmar». Falta, sobretudo, a certificação: pedir à AGT o número de validação, que entra em `SOFTWARE_VALIDATION_NUMBER`.


## Fase 5: o que acrescenta valor comercial

Implementado a partir das sugestões feitas depois de analisar um SAF-T (AO) real:

1. **Documentos de trabalho** (OR orçamento, PP proforma, GT guia de transporte): numerados em séries próprias, sem valor fiscal, **não são comunicados à AGT** (estado `NOT_APPLICABLE`), com aviso impresso. Podem ser convertidos em FT ou FR com as mesmas linhas (uma só vez). Entram no SAF-T em `WorkingDocuments`. *Por confirmar*: códigos OR/PP/GT, estrutura exacta de `WorkDocument` e requisitos legais da guia de transporte.
2. **Caixa (POS)**: venda rápida (FR) com pesquisa de produto, carrinho, forma de pagamento e talão térmico de 80 mm (`/print?format=thermal`).
3. **Forma de pagamento** na factura/recibo (NU, TB, MB, CD, CC, CH, OU), impressa e no PDF.
4. **Dados completos** de cliente e empresa (cidade, código postal, telefone, e-mail, província), editáveis e usados no SAF-T.
5. **Relatórios de fecho**: vendas por dia, produto e cliente, resumo do IVA e antiguidade das dívidas, com CSV (separador `;`, vírgula decimal, UTF-8 com BOM) para Excel. Anulados, recibos e documentos de trabalho não contam; as notas de crédito subtraem. *Por confirmar*: tratamento das facturas de adiantamento no resumo do IVA.
6. **Importação** de clientes e produtos de `.xlsx` ou `.csv`, com modelo, erros por linha (numeração do ficheiro) e duplicados ignorados.
7. **Envio do PDF por e-mail** via SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`); fica no registo de auditoria. Sem SMTP configurado a interface avisa.
8. **Painel multi-empresa** (administrador principal): por empresa, documentos, por enviar, atrasos de 24 h, dias sem AGT, contingência e bloqueio.

9. **Fecho mensal** (`/api/closing`, vista «Fecho do mês», CSV para Excel): vendas, notas de crédito, vendas líquidas, retenção, IVA por taxa, documentos por tipo (emitidos e anulados), cobrado por forma de pagamento, anulados com motivo, estado perante a AGT, contingência, verificação de falhas na numeração e dívidas por receber. Limitação: as dívidas são as de hoje, não as do último dia do mês (o saldo não guarda histórico).

Erro encontrado e corrigido nesta fase: a impressão (A4 e talão) mostrava `{rows}` em vez das linhas do documento; passou a haver um teste que o impede.

## O que continua por validar

- SAF-T contra o XSD oficial (não temos o ficheiro) e blocos nunca vistos num ficheiro real (recibos, retenções, NC, IVA a 14%).
- Comunicação com a AGT real (URLs e processo de certificação do produtor não são públicos): só testado com simuladores.
- Windows (`Iniciar.bat`), carga e segurança em produção (HTTPS, cópias, palavra-passe das chaves).
- **O software não está certificado e não pode ser vendido ou usado para facturar até a AGT o certificar.**


## Fase 6: formatos de instalação (19-12-2026)

Decisão do utilizador: **sem telemóveis nem tablets**; cada cliente tem o **seu servidor**; tem de funcionar **sem internet**; Windows (32 e 64 bit), Mac e website.
- `facturacao/launcher.py`: arranque local (pasta de dados do utilizador, segredo das chaves, cópia diária com 30 dias de histórico e segunda pasta opcional, modo rede local, restauro, instância única, porta livre). Testado.
- `packaging/`: receita PyInstaller, scripts de build para Windows e Mac e workflow de GitHub Actions. **Só o executável de Linux foi construído e testado.**
- `Dockerfile` e `website/`: servidor próprio na internet com PostgreSQL e HTTPS (Caddy), cópia diária. **Não testado com Docker** (sem Docker no ambiente); apenas validados o YAML e o comando de arranque.
- Ver `INSTALACAO.md` para o guia e os limites (versões mínimas de Windows e Mac, avisos de SmartScreen e Gatekeeper, 32 bit por confirmar).


## Fase 7: interface e funcionalidades de balcão (19-12-2026)

- **Interface nova**: menu lateral agrupado e filtrado por perfil, ecrã inicial (hoje, mês, por comunicar, por receber, 7 dias, stock baixo, últimos documentos e «primeiros passos»), estados em português, orçamentos sem bloco AGT, aviso compacto, modo escuro manual, atalhos (Alt+I/C/N/D/K/P e «/»), ajuda no ecrã.
- **Documentos**: pesquisa (número, cliente, NIF), filtros (tipo, estado, datas, cliente) e paginação; **duplicar** documento; **rascunhos** por utilizador; pesquisa de cliente e produto (nome, código ou código de barras) no novo documento.
- **Clientes**: ficha com vendas líquidas, dívida e últimos documentos. **Produtos**: edição (descrição, preço, unidade, código de barras, stock, activo); o IVA e o código não se editam.
- **Stock** (opcional por produto): movimentos que só se acrescentam. FT e FR tiram; nota de crédito repõe só se se marcar «repor no stock»; anulação repõe; orçamento, proforma e guia não mexem. Empresa escolhe permitir ou bloquear stock negativo. Aviso na venda.
- **Caixa**: abrir com fundo de maneio e fechar com contagem e diferença; desconto percentual na venda; troco; leitor de código de barras; criar cliente na hora. A sessão delimita-se por número de documento (não pelo relógio).
- **Perfis**: administrador, operador, caixa (só factura/recibo, clientes e a sua caixa), contabilista (só leitura). Aplicado de forma central no servidor, não só no menu.
- **Logótipo e cor** nos documentos (HTML e PDF). Só PNG/JPEG até 200 KB, validado pelos primeiros bytes; SVG recusado.


## Fase 8: limites da fase 7 ultrapassados (20-12-2026)

- **Devoluções em numerário no fecho de caixa**: a nota de crédito aceita «meio de devolução»; fica em `cash_refunds` e a caixa do utilizador desconta as devoluções em numerário (as feitas por outros meios aparecem na linha de devoluções mas não saem da gaveta). Uma NC sem meio de devolução fica em crédito e não mexe na gaveta.
- **Perfil Caixa só vê os seus documentos** (lista, pesquisa, ver, imprimir e PDF); os dos colegas dão 404. O Caixa também deixou de ver o custo dos produtos e não acede a fornecedores e compras.
- **Orçamento → factura**: mostra o aviso de stock insuficiente (ou bloqueia, se a empresa não admite stock negativo).
- **Imutabilidade**: gatilhos em SQLite e PostgreSQL impedem alterar ou apagar movimentos de stock e devoluções registadas.
- **Fornecedores e compras** (registo interno, fora do SAF-T): uma compra dá entrada em stock (movimento «Compra») dos produtos com controlo de stock e guarda o último custo. Serviços não se compram.
- **Relatório de margem por produto**: vendas sem IVA menos quantidade × **último** custo de compra. É uma aproximação (não é custo médio nem FIFO); produtos sem custo ficam com custo 0 e marcados `sem_custo`.

126 testes (`pytest`), todos a passar em SQLite e em PostgreSQL 16 real; interface percorrida no Chromium sem erros de JavaScript.

Limites conhecidos desta fase:
- **Sem stock por armazém, lote ou validade** (mudança grande: propõe-se como fase própria).
- As compras não têm anulação nem devolução ao fornecedor: corrige-se com um ajuste de stock (fica registado).
- Custo = último preço de compra; não há custo médio ponderado.
- Nada disto foi validado por um contabilista nem pela AGT; só a interface foi percorrida num browser real (Chromium).

## Fase 9: localização em Angola (20-12-2026)

- Clientes e «Dados da empresa» passam a ter **Província** (21), **Município** (lista), **Cidade** (sugestões), **Bairro** (texto) e **Rua / nº / referência**. Novas colunas: `customers.province/municipality/neighborhood`, `companies.municipality/neighborhood`. A província do cliente vai para o SAF-T (`Province`).
- Dados em `ANGOLA` no `static/index.html`. **Por confirmar:** os municípios são os da lista anterior à reforma de 2024 (164); as províncias novas (Cuando, Cubango, Moxico Leste, Icolo e Bengo) mostram os municípios da província de origem. Há sempre «Outro (escrever)».
- Bairros: texto livre (não há lista oficial completa à mão).
- 128 testes a passar em SQLite.

## Fase 10: modelo de factura A4 e extracto de vendas (21-12-2026)

Feito a partir de dois modelos que o utilizador enviou (só o desenho; nenhum dado de clientes foi copiado e o número de validação que aparece neles pertence a outro programa e **não** é usado).

- **Factura A4 (HTML e PDF)**: emitente (NIF, Tel, Província, Endereço, E-mail), caixa do cliente (Tel, Província, Endereço, Cliente nº), «Original / 2.ª via» com QR, tabela com Código, Descrição, Qtde, P.Unit, Desc%, Taxa%, Motivo Isenção e Total, resumo por taxa, retenção, meio de pagamento, operador, totais (desconto comercial, total s/ imposto, total a pagar), **valor por extenso** (`extenso.py`), «Impresso» e rodapé. O talão de 80 mm não mudou.
- **Observações por documento** (`documents.notes`, impressas; não entram no hash nem no SAF-T) e **rodapé da empresa** (`companies.footer_note`: IBAN, dados bancários).
- **Extracto de vendas em PDF** (Relatórios → «Extracto de vendas (PDF)»): A4 horizontal, totais a transportar, quadro de resumo. Anulados aparecem e não somam; NC vai a débito.
- Limites: a «data de vencimento» mostra a data do documento (ainda não há prazo de pagamento); «Imposto de Selo» do modelo **não** foi incluído (regra por confirmar); o «Regime» (Geral/Simplificado) e o «Técnico» do modelo não existem no programa; o texto «bens/serviços colocados à disposição do adquirente…» vem do modelo e está por confirmar na lei.
- 131 testes a passar em SQLite e PostgreSQL.

## Fase 11: início novo e exportação do SAF-T à vista (21-12-2026)

- **Início** redesenhado (inspirado numa captura que o utilizador enviou): 4 cartões com cor e mini-gráfico, contadores, gráfico de vendas 7/14/30 dias, actividade recente, documentos recentes com estado, tarefas a ver e acesso rápido.
- **Exportar SAF-T** passou a ter entrada própria no menu (Relatórios), com ano e mês; antes só estava dentro de «AGT e contingência». O contabilista também pode exportar (o Caixa não). O aviso de que o ficheiro **não foi validado contra o XSD da AGT** aparece no ecrã.
- Menu «Administração» renomeado para «Definições»; interruptor de modo escuro no fundo do menu.
- 132 testes (SQLite e PostgreSQL).

## Fase 12: marca VGT e ecrã de entrada (21-12-2026)

- Nome do software: **VGT**. Cores: preto e azul (cabeçalho e menu pretos, azul como cor de destaque; modo escuro preto/azul).
- **Ecrã de entrada** novo (ecrã inteiro: painel azul com a marca, painel preto com «Bem-vindo», utilizador, palavra-passe com «ver», Enter para entrar) e o mesmo desenho na instalação. Cabeçalho e menu só aparecem depois de entrar.
- `SOFTWARE_PRODUCT_ID` por defeito passou a «VGT» (vai no SAF-T e na comunicação à AGT). **Confirmar o nome exacto a registar na certificação.** As pastas de dados mantêm o nome antigo para não perder dados.
- O ecrã de entrada foi desenhado de raiz: não usa a marca, os logótipos nem os elementos gráficos de outro produto.
- 132 testes (SQLite e PostgreSQL).

## Fase 13: tudo preto e azul, menu horizontal, dados bancários (21-12-2026)

- Só tema escuro preto e azul (modo claro e interruptor removidos; documentos impressos continuam brancos).
- **Entrada e instalação centradas**: marca VGT, cartão central sobre fundo preto com brilho azul.
- **Menu horizontal no topo** (inspirado na estrutura de um programa de que o utilizador mostrou fotografias; marca, nomes e números de certificado não foram usados): Painel, Caixa, Facturas, Proformas, Orçamentos, Notas de débito (abrem a lista filtrada), Cadastros, Relatórios, Configurações (listas). Botão «+» de criação rápida, notificações (por comunicar à AGT, stock baixo), ajuda, utilizador e perfil, rodapé com versão e estado de validação AGT. Os perfis continuam a ver só o que podem.
- **Dados bancários** (Configurações): tabela `bank_accounts`, só o administrador cria/desactiva (contabilista só lê, caixa sem acesso); as contas activas são impressas como «Coordenadas bancárias» nas facturas A4 (HTML e PDF).
- **Novo documento** em duas colunas: itens à esquerda, informações do documento à direita.
- Ainda NÃO feito (existia na foto): armazéns/contagens, «Taxa de imposto» editável, preferências do utilizador, contagem de dias da licença.
- 133 testes (SQLite e PostgreSQL).

## Fase 14: aplicação para Windows e Mac (21-12-2026)

- O programa abre numa **janela própria** (pywebview: Edge WebView2 no Windows, WebKit no Mac), sem janela preta; se não for possível, abre no browser. Ao fechar a janela o servidor pára.
- `packaging/facturacao.spec`: executável «VGT» sem consola; no Mac gera `VGT.app`. `packaging/instalador.iss` (Inno Setup) gera `VGT-Instalador.exe`. Workflow GitHub Actions gera Windows 64/32 bit e Mac Intel/Apple Silicon (+ .dmg). Ver `packaging/LEIA-ME-INSTALADORES.txt`.
- **Nada disto foi executado em Windows nem Mac.** Testado só o arranque do launcher no Linux (com e sem pywebview em falta).

## Fase 15: logótipo oficial e novo ecrã de entrada (21-12-2026)

- Logótipo oficial (emblema + «VGT Facturação») em `facturacao/static/assets/` (servido em `/assets`), no ecrã de entrada, no cabeçalho e como ícone da página.
- Cores tiradas do logótipo: **preto dominante**, azul `#0f86d6` secundário, verde `#14b88a` para estados positivos e pormenores (linha do cabeçalho, mini-gráfico, «Activa»).
- Ecrã de entrada e de instalação em dois lados: informação e logótipo grandes à esquerda sobre fundo geométrico preto/azul, avatar, «Bem-vindo», utilizador, palavra-passe, «Confirmar» e «Cancelar» à direita. Desenho próprio; não usa marca nem elementos de outro produto.
- O slogan «Facturação certificada e segura» do ficheiro do logótipo NÃO é mostrado enquanto o software não tiver número de validação da AGT.

## Fase 16: SAF-T validado contra o XSD e dossier de certificação (21-12-2026)

- XSD de Angola 1.01_01 incluído (`facturacao/schemas`, repositório público ASSOFT; confirmar com a AGT). O SAF-T gerado passou a validar: `SoftwareValidationNumber` = «0» enquanto não há número, `ProductID` = «produto/produtor». Botão «Validar contra o XSD» e endpoint `/api/saft/validar`. 135 testes.
- `docs/CERTIFICACAO-AGT.md`: dossier com o que cumpre, o que falta e o que perguntar à AGT. Identificado problema de arquitectura: **chaves do produtor geradas por instalação** (a AGT regista uma só).
- `scripts/exportar_chaves_publicas.py`.

## Fase 17: acabamento (22-12-2026)
- Erros técnicos do browser deixam de aparecer ao utilizador: mensagens em português («não foi possível falar com o programa», «ocorreu um erro inesperado», campos obrigatórios com nomes em português) e botão «Voltar ao Painel».
- Emojis substituídos por ícones desenhados (SVG) no menu, painel e acesso rápido.
- `docs/MANUAL-DO-UTILIZADOR.md/.docx`: manual curto. O contacto de suporte tem de ser preenchido pela empresa.

## Fase 18: condições de pagamento e vencimento (22-12-2026)
- Facturas, notas de débito, facturas de autofacturação e globais podem levar «Pronto pagamento / 15 / 30 / 45 / 60 / 90 dias». Guarda `payment_terms` e `due_date` (não entram no hash nem no SAF-T), imprime «Condições de pagamento · Vencimento» (A4 e PDF), mostra «Vencida» na vista do documento e a coluna «Vencido» em Por receber. Factura-recibo ignora o prazo.

## Fase 19: conta corrente do cliente (22-12-2026)
- `statement.py`, endpoints `/api/customers/{id}/statement` (JSON) e `/statement/pdf`; ecrã Relatórios > Conta corrente de cliente e botão na ficha do cliente. Débito: FT, ND, FA, FG. Crédito: RC e NC sobre esses documentos. Fora: FR (paga na hora), anulados, perfil Caixa (403). Saldo anterior + saldo corrente linha a linha.
- Corrigido: linha de documento sem produto dava erro 500; agora 400 com mensagem clara. 138 testes.

## Fase 20 — Avenças (facturas recorrentes)
- Tabelas `subscriptions` e `subscription_items`; módulo `facturacao/subscriptions.py`.
- Menu Cadastros ▸ Avenças: criar, activar/desactivar, "Emitir" (uma factura FT por período, por confirmação de uma pessoa; o programa nunca emite sozinho).
- A emissão usa o fluxo normal de FT (hash, numeração, AGT). Avenças não são editáveis: desactivar e criar nova.
- Caixa sem acesso; contabilista só leitura. Tarefa "N avença(s) por emitir" no Painel.
- Testes: 138 passam + 1 ignorado (SQLite); PostgreSQL 138 passam + 1 ignorado.

## Fase 21 — Retenções, categorias/marcas e Painel
- Relatório «Mapa de retenções na fonte» (`/api/reports/retencoes`, CSV incluído): um documento por linha, NC com sinal negativo, total no fim.
- Produtos com `category` e `brand` (criar/editar/pesquisar) e relatório «Vendas por categoria e marca».
- Painel: Top 5 produtos e clientes do mês; facturação mensal por tipo de documento (ano corrente).
- Testes: 139 passam + 1 ignorado em SQLite e em PostgreSQL.

## Fase 22 — Preparação do app Windows/Mac
- CORRIGIDO (real): a gravação na base de dados terminava DEPOIS de a resposta sair; um pedido seguinte rápido podia não ver os dados (ex.: login logo após a instalação). Agora `Depends(conn_dep, scope="function")`; requer fastapi>=0.121.
- Teste de arranque completo pelo lançador (pasta com espaços e acentos, servidor real, PDF, SAF-T, XSD, cópia diária).
- Executável compilado e arrancado em Linux (ficheiro único e modo pasta). Ícones `packaging/vgt.ico/.icns`; Mac passa a modo pasta dentro de VGT.app; descargas activadas na janela pywebview; testes do workflow não bloqueiam o instalador.
- 140 testes passam + 1 ignorado, em SQLite e PostgreSQL. Nunca executado: Windows, Mac, pywebview, Inno Setup, GitHub Actions.

## Fase 23 — Análise técnica e segurança
Ver `docs/ANALISE-TECNICA.md`. Limite de tentativas de login (429) com registo na auditoria, `/api/logout`, caixa só vê os seus documentos e não vê fichas de clientes, mudança da própria palavra-passe para todos os perfis, CSV sem fórmulas, 400 em vez de 500 em linhas incompletas, testes de propriedades (hypothesis; requer `pip install hypothesis` para os correr). 146 testes + 1 ignorado em SQLite e PostgreSQL.

## Fase 24 — Janela própria (app de secretária)
- TESTADO numa janela real (pywebview + Qt, ecrã virtual em Linux): arranque, ver factura, pré-visualizar impressão, «Guardar PDF» com diálogo nativo e nome certo, fechar a janela pára o servidor.
- Descargas na janela: antes o ficheiro era oferecido com um nome aleatório; agora `_Api.save` abre «Guardar como» com o nome correcto e mostra «Guardado em… [Abrir]».
- Impressão: já não depende de `window.open` (que cada sistema trata de maneira diferente). Há uma pré-visualização dentro do programa com «Imprimir» (do próprio documento), «Guardar PDF» e «Fechar». No Mac, onde a impressão directa pode não funcionar na janela, usa-se «Guardar PDF» e abrir.
- Windows: força o motor Edge (WebView2); se não existir, abre no browser. Excluídas do executável as bibliotecas Qt/GTK (voltou a 129 MB).
- NÃO testado: janela em Windows (WebView2) e Mac (WebKit); instalador; workflow.

## Fase 25 — Melhorias da primeira versão
- Cópias de segurança no programa (Configurações ▸ Cópias de segurança, só administrador principal e só na versão instalada/janela): listar, «Fazer cópia agora», «Guardar fora» (diálogo «Guardar como»), «Restaurar» e «Restaurar a partir de um ficheiro…». O restauro fica preparado (`restaurar.zip`) e aplica-se no arranque seguinte; os dados anteriores ficam em `copias/antes-do-restauro-*.db`. Testado de ponta a ponta (API, interface, reabertura).
- Windows em modo pasta (`dist\VGT\VGT.exe`): arranque ~1 s em vez de vários segundos e menos alertas de antivírus. `VGT_ONEFILE=1` gera ficheiro único. O instalador Inno copia a pasta toda. (Compilação em Linux testada; em Windows por testar.)
- 148 testes + 1 ignorado em SQLite e PostgreSQL.

## Versão 0.2.0 (anterior)
Passa a 0.2.0 (Fases 20–25: avenças, conta corrente, vencimentos, retenções, categorias, Painel, segurança, janela própria, cópias no programa). A versão está em dois sítios que têm de ficar iguais: `facturacao/service.py` (SOFTWARE_VERSION) e `packaging/instalador.iss` (AppVersion).

## Versão 0.3.0 — Fase 26 (diálogos e acções seguras; inspirada nas HIG Apple/iOS e One UI)
- Diálogos próprios do VGT (`dlg/ask/askText/tell`) em vez de `confirm/prompt/alert` do sistema (pouco fiáveis na janela do programa).
  Botões com o nome da acção, «Cancelar» à esquerda e a acção à direita; Esc cancela; acções destrutivas (anular, restaurar cópia, apagar rascunho) em vermelho com o foco inicial em «Cancelar» (um Enter distraído não as executa).
- `lock()`: o botão fica bloqueado com «A emitir…/A gerar…» enquanto a operação corre (evita duplo clique e documentos duplicados); aplicado a emitir, converter, recibo, nota de débito/crédito, anular, fechar caixa, venda na caixa, avenças, cópias, e-mail e a todas as exportações/PDF.
- Notas de crédito passam a pedir confirmação; avisos de sucesso passam a «toast».
- Versão 0.3.0 (`service.py` e `instalador.iss`).
- Próximas versões planeadas: 0.4.0 cor/contraste/estados; 0.5.0 nova interface (menu lateral, cartões com variação, gráfico de área); depois listas, formulários e atalhos.

## Versão 0.4.0 — Fase 27 (cor, contraste e estados)
- Contrastes medidos (WCAG): botão preenchido passa a `--brandd:#0d6fb5` (branco sobre ele 5,3:1; antes 3,9:1); texto do rodapé `#8190ab` (5,9:1). Restantes pares texto/fundo já estavam acima de 4,5:1.
- Todos os estados (`.pill`) levam símbolo antes do texto (✓ ok, ✕ erro/anulado, ! por comunicar, • neutro): a cor deixa de ser o único sinal.
- Foco visível (anel azul) em botões e campos. Verificado a 680 px de largura (≈200 % de ampliação): sem scroll horizontal em 16 ecrãs.

## Versão 0.5.0 — Fase 28 (nova interface: menu lateral)
- Menu lateral escuro (Plataforma / Cadastros / Relatórios / Sistema) com as mesmas entradas e permissões do menu superior; o botão ☰ no cabeçalho alterna entre lateral e superior (guardado no browser). Abaixo de 900 px usa-se sempre o menu superior.
- Cartões do Painel com variação face ao período anterior (▲/▼ %), novo cálculo no servidor: `month_prev` e `sales30_prev` em `/api/home`.
- Gráfico de vendas em área com degradê, linha-guia e etiqueta ao passar o rato.
- `BUILD` do ecrã e do servidor passa a 14 (têm de ser iguais). Versão 0.5.0 em `service.py` e `instalador.iss`.

## Versões 0.6.0 e 0.7.0 — Fase 29 (listas, formulários e teclado)
- Listas (clientes, produtos, stock, avenças, fornecedores, utilizadores, compras, séries, cópias): clique no título da coluna ordena (▲/▼, também com Enter/Espaço); a ordenação mantém-se ao filtrar; contador «N registos» / «A mostrar N de T registos». Opt-in com `class="st"` na tabela (as tabelas de relatórios não são ordenáveis para não misturar totais).
- Estados vazios com botão (clientes, produtos, documentos).
- Documentos: a pesquisa corre ao escrever (450 ms) e mantém o foco.
- Novo documento: cursor no campo Cliente; retenção, condições de pagamento e observações recolhidas em «Mais opções» (abrem sozinhas ao carregar rascunho ou duplicar); Enter na quantidade/desconto adiciona a linha e devolve o foco ao produto; Ctrl+S guarda rascunho; Ctrl+Enter emite (com confirmação).
- Ajuda → Atalhos actualizado. Versão 0.7.0 (`service.py`, `instalador.iss`). Sem alterações no servidor.
- Por fazer: validação ao sair do campo (NIF/datas), valores por defeito na factura além do que já existe, selecção múltipla em lote, modo claro, lembrar filtros/colunas.

- Dependências: `requirements.txt` passa a ter só o que o programa precisa; `pytest` e `hypothesis` foram para `requirements-dev.txt` (testes e GitHub Actions). Assim a instalação no Windows não falha por uma ferramenta de testes.

## Versão 0.7.1
- Gráfico de vendas do Painel com curva suave (interpolação monótona: passa por todos os pontos e nunca desce abaixo de zero) em vez de picos em linha recta.

## Versão 0.7.2
- Corrigido: o ecrã de entrada ficava pequeno e com margens pretas (regressão da 0.5.0: o limite de largura do menu lateral apanhava o ecrã de login). Agora ocupa a janela toda (testado a 700, 1579 e 1920 px).

## Versão 0.8.0 — Fase 30 (ecrã de entrada)
- Novo ecrã de entrada no estilo do Painel: cartão escuro com cantos redondos, campos de 52 px, painel esquerdo com a marca, estado de validação AGT e três cartões (regras da AGT, sem internet, dados protegidos). Em janelas estreitas fica só o cartão.
- Campos novos: aviso de Caps Lock, «Ver/Ocultar» a palavra-passe, «Lembrar o utilizador» (só o nome, neste computador), botão «A entrar…» bloqueado durante o pedido, foco na palavra-passe quando o utilizador está lembrado. Ecrã de instalação com o mesmo estilo.
- **Recuperação de acesso**: «Esqueceu a palavra-passe?» explica o caminho. Quem tem acesso à pasta dos dados cria `redefinir-palavra-passe.txt` (linha 1 utilizador, linha 2 nova palavra-passe); o VGT aplica-o ao arrancar (`launcher.apply_password_reset`), regista `PASSWORD_RESET_FILE` na auditoria e apaga o ficheiro. Uma palavra-passe nova (por ficheiro ou alterada por um administrador) deixa de contar as tentativas falhadas anteriores (desbloqueia o utilizador). Teste `test_recuperar_palavra_passe_por_ficheiro`.
- Não incluído: escolher a empresa (o utilizador é único na instalação), recuperação por e-mail (precisaria de servidor de correio configurado).

## Versão 0.8.1
- Ecrã de entrada limpo: removidos do lado esquerdo o estado de versão/AGT, os três cartões e o copyright; fica só a marca VGT centrada. A versão e o aviso de falta de validação da AGT continuam visíveis dentro do programa (faixa e rodapé).

## Versão 0.9.0 — fundos do ecrã de entrada
- Três fundos animados (lentos, desligam-se com «reduzir movimento» do sistema), só em SVG/CSS: **B ondas** (por defeito: pontos, ondas azul/verde e brilhos), **A constelação** (rede de pontos e linhas, os verdes piscam), **C facetas** (o triângulo do logótipo, o fundo anterior).
- Para comparar no browser: `http://127.0.0.1:8000/?fundo=A`, `?fundo=B` ou `?fundo=C`. O escolhido passa a fixo numa próxima versão (função `authBg`).

## Versão 0.9.1
- Mais três fundos para o ecrã de entrada: **D aurora** (manchas de luz azul/verde a flutuar), **E documentos** (facturas, QR, «Kz», «IVA», «SAF-T» a subir devagar, muito discretos), **F cidade ao anoitecer** (silhueta urbana com janelas acesas e baía). Comparar com `/?fundo=D`, `E` ou `F` (A, B, C da 0.9.0 mantêm-se; B é o actual por defeito).
- O logótipo não foi alterado: ficheiros iguais e tamanho original (190 px; na 0.8.1 tinha subido para 230 e foi reposto).

## Versão 1.0.0-rc.1 (build 15)
- **Login:** fica só o fundo B (ondas); os outros cinco foram removidos. O logótipo não foi tocado.
- **Validação de campos:** NIF (10 dígitos, ou 9 dígitos + 2 letras + 3 dígitos, ou 999999999), e-mail e telefone verificados ao sair do campo, com mensagem em três partes (o que está mal, porquê, o que fazer). O valor escrito nunca é apagado. O servidor repete as verificações (clientes e fornecedores).
- **Emitir:** fica desactivado e diz o que falta (período na factura global, origem e destino na guia). Quantidade e desconto aceitam vírgula.
- **Cliente duplicado:** criar outra vez o mesmo nome com o mesmo NIF dava erro interno; agora devolve uma mensagem clara.
- **Mensagens:** as mensagens em português geradas no ecrã eram substituídas por «erro inesperado»; corrigido (`perr`).
- **Acções em lote:** na lista de documentos, caixas de selecção, «seleccionar todos da página», barra «N documentos seleccionados» e **Descarregar PDF (ZIP)** (máximo 50). Anular em lote ficou de fora de propósito.
- Fica para a versão seguinte: botões de escolha (rádio) em vez de listas curtas, menos confirmações, e a exportação da lista completa.
- Testes: 151 passam, 1 ignorado. Versão do programa: 1.0.0-rc.1 (service.py e instalador.iss).

## Versão 1.0.0-rc.2 (build 16)
- **Logótipo:** ao escolher uma imagem grande dava «erro inesperado» (o limite era 200 KB e a mensagem real estava escondida). Agora a imagem é reduzida sozinha para caber em 600×240 px e abaixo de 190 KB, mantém a transparência no PNG e passa a JPEG com fundo branco se for preciso. Uma imagem de 26 MB ficou com 104 KB. Se mesmo assim não couber, a mensagem diz que provavelmente é uma página inteira e pede para recortar só o logótipo.
- Mensagens de erro de ficheiro mais claras (formato, ficheiro danificado).

## Versão 1.0.0-rc.3 (build 17): regime de IVA da empresa
- Nova definição **Regime de IVA** (geral, simplificado, exclusão), na instalação, na criação de empresas e em Configurações. Mudar de regime pede confirmação e fica no registo de auditoria.
- **Simplificado e exclusão:** os documentos novos saem a 0% com o código M00 ou M04, sem IVA liquidado, com a menção «IVA — Regime Simplificado» ou «IVA — Regime de Exclusão» no HTML, no PDF e no ecrã. A menção deduz-se das linhas do documento, por isso os antigos não mudam.
- O cabeçalho mostra o regime; o rascunho mostra IVA 0 e avisa.
- Bases antigas: a coluna nova é acrescentada sozinha com «GERAL» (corrigido o código que não punha aspas em valores de texto).
- Resumo da lei e do que falta em `docs/REGIMES-IVA.md`.
- **Ainda não faz:** os 7% do simplificado, a declaração simplificada, o mapa de fornecedores da exclusão, o alerta de limiares, o IVA de caixa e as edições por licença.

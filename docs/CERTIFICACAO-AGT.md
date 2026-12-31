# Dossier de certificação AGT — VGT (fase 30)

Estado em 21-12-2026. **O VGT NÃO está certificado.** Este documento é o ponto de situação para levar à AGT.
Os requisitos abaixo vêm dos PDFs que o utilizador forneceu (DP 71/25, DE 683/25, DP 312/18) e de um projecto de decreto
de 2018 público («Regras e Requisitos para Validação de Sistemas», rascunho, sem número). O que não está confirmado
com a AGT está marcado «por confirmar». O processo oficial do produtor (formulários, prazos, ambiente de testes, taxas) **não foi encontrado**.

## 1. O que o programa já cumpre (testado: 135 testes)

| Requisito | Estado | Onde |
|---|---|---|
| Hash RSA em cadeia por série (modelo clássico) e 4 primeiros caracteres impressos | Feito | `crypto.py`, `render.py`, `pdf.py` |
| Documentos fiscais imutáveis depois de emitidos (sem alterar nem apagar) | Feito, com gatilhos na base de dados | `db.py` |
| Numeração sequencial sem saltos, por tipo e série | Feito | `series.py` |
| Anulação só por nota de crédito com motivo; rectificação | Feito | `service.py` |
| Texto «Processado por programa validado n.º …/AGT» (ou «sem validação») nos documentos | Feito | `render.py`, `pdf.py` |
| Comunicação à AGT: JSON, JWS RS256 do software e do documento, reenvio, contingência 24 h, bloqueio 60 dias | Feito, **só testado com simulador** | `payload.py`, `agt_client.py` |
| SAF-T (AO) 1.01_01 | Feito e **valida contra o XSD** (ver 2) | `saft.py`, `saft_xsd.py` |
| Perfis de utilizador, registo de auditoria, palavras-passe cifradas | Feito | `app.py`, `service.py` |
| Cópia de segurança diária, funciona sem internet | Feito | `launcher.py`, `backup.py` |

## 2. Validação do SAF-T
- XSD usado: `facturacao/schemas/SAFTAO1.01_01.xsd`, do repositório público «assoft-portugal/SAF-T-AO» (licença MIT), que o descreve como XSD oficial do Governo de Angola. **Não veio da AGT: confirmar a versão em vigor.**
- Resultado: o ficheiro gerado valida (facturas, facturas-recibo, recibo, nota de crédito, factura anulada, consumidor final). Os dois erros iniciais (número de validação «PENDENTE» e `ProductID` sem produtor) foram corrigidos.
- Não testado com: documentos de outros tipos (ex.: guias de transporte), moedas estrangeiras, empresas com muitas isenções diferentes.
- No programa: Relatórios > Exportar SAF-T > «Validar contra o XSD».

## 3. O que falta (por ordem)
1. **Falar com a AGT** (Central de Apoio ao Contribuinte, +244 923 16 70 10) e perguntar: formulário e prazos do pedido de certificação de produtor, ambiente de testes (URL e credenciais), taxas, lista de testes que fazem, versão do SAF-T em vigor, formato exacto do número de série dos documentos, como se comunica uma anulação.
2. **Chaves do produtor.** Hoje cada instalação gera as suas próprias chaves do produtor (`keys/producer_*.pem`). Para certificar, a AGT regista **uma** chave pública do software. É preciso gerar um par único, guardar a privada em segurança e distribuí-la às instalações (ou usar um serviço central de assinatura). **Isto é uma decisão de arquitectura ainda por tomar.** A chave pública pode exportar-se com `scripts/exportar_chaves_publicas.py` (a Declaração Modelo 8 do projecto de 2018 pedia a chave pública em .txt: por confirmar se continua assim).
3. **Nome do produto e produtor** a registar: variáveis `SOFTWARE_PRODUCT_ID` (por omissão «VGT»), `SOFTWARE_PRODUCER_NIF`, `SOFTWARE_PRODUCER_NAME`. É preciso ter empresa produtora com NIF.
4. Ligar à API real da AGT e corrigir o que diferir do simulador (URL, autenticação, campos).
5. Receber o número de validação («n.º/AGT/ano») e pô-lo em `SOFTWARE_VALIDATION_NUMBER`. Só então o rodapé passa a «Processado por programa validado n.º …».
6. Testar em Windows e Mac reais (os instaladores nunca foram executados).
7. Revisão por um contabilista/jurista e, se possível, por alguém que já tenha certificado software.

## 4. O que NÃO pode ser feito antes da certificação
Vender o VGT como software certificado, mostrar «facturação certificada» na interface ou usar números de validação de outros programas.

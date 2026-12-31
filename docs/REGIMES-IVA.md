# Regimes de IVA e facturação electrónica (resumo para o VGT)

Fontes lidas: Lei 7/19 (Código do IVA), **Lei 14/23** (altera e republica o Código), **Lei 14/25 (OGE 2026)**, arts. 23.º e 35.º, e **Decreto Presidencial 71/25** (regime jurídico das facturas). Os dois primeiros e o último eram digitalizações (OCR): confirmar os números no Diário da República antes de os fixar em código.

## Regimes (Lei 14/23)
| | Geral | Simplificado | Exclusão |
|---|---|---|---|
| Quem | volume do ano anterior ≥ 350 M Kz; indústria transformadora > 25 M Kz; ou opção voluntária | ≥ 25 M e < 350 M Kz | < 25 M Kz |
| Taxa | 14%; 7% hotelaria e restauração; 5% bens alimentares de amplo consumo e insumos agrícolas (anexos I e II); 1% Cabinda | 7% sobre o efectivamente recebido (inclui isentas e adiantamentos) | fora do IVA |
| Menção na factura | — | «IVA — Regime Simplificado» (art. 69.º-B n.º 2) | «IVA — Regime de Exclusão» (art. 64.º n.º 4) |
| Dedução | normal | 10% do IVA suportado (90% vai ao imposto sobre o rendimento) | pode abater até 10% do IVA suportado ao imposto sobre o rendimento, com o mapa de fornecedores |
| Declarações | periódica mensal | simplificada mensal | só início/cessação e mapa de fornecedores mensal |

Outros pontos: regime de caixa (art. 66.º, opção do geral até 2 mil M Kz, mínimo 3 anos); passagem ao geral obriga a ficar 5 anos (art. 61.º); a AGT pode mudar o regime oficiosamente (art. 61.º n.º 7). **OGE 2026 art. 23.º:** quem ultrapassa os limiares tem de mudar de regime até ao fim do mês seguinte; 5% para equipamentos industriais (fabricante). **Art. 35.º:** isentas de IVA e Imposto de Selo as transacções por plataformas de pagamento móvel autorizadas pelo BNA.

## Facturação (Decreto Presidencial 71/25)
- Facturação electrónica **obrigatória** no regime geral e no simplificado; a exclusão **pode aderir** (art. 16.º). Software **validado pela AGT** (art. 17.º n.º 2) e comunicação das facturas em SAF-T (art. 25.º).
- O software comunica a actividade e o valor global das vendas **de dois em dois meses**; falha superior a **60 dias bloqueia** a emissão (art. 17.º n.os 4 e 5). O VGT já bloqueia aos 60 dias.
- Contingência (art. 18.º): menção «emitido em contingência, pendente de autorização».
- Factura leva a identificação do software validado, o hash e o número de validação (art. 10.º n.º 1 j), e o motivo da não liquidação com a norma legal (alínea f).
- Operações ≥ 25 M Kz: factura electrónica ou Portal do Contribuinte (art. 38.º).
- Transição (art. 37.º): nos 12 meses seguintes ao Decreto Executivo com a estrutura de dados (art. 36.º), só Grandes Contribuintes e fornecedores do Estado são obrigados; os outros usam software certificado.
- **Em falta:** o Decreto Executivo do art. 36.º (estrutura de dados e especificações técnicas do software).

## Estado no VGT
- 1.0.0-rc.3: regime na empresa (geral, simplificado, exclusão). Fora do geral, os documentos saem a 0% com M00/M04, com a menção impressa; mudança de regime em auditoria.
- Por fazer: cálculo e declaração simplificada (7% do recebido), mapa de fornecedores da exclusão e benefício de 10%, alerta de limiares, IVA de caixa, edições por licença.
- Por confirmar com a AGT: se a factura do regime simplificado discrimina IVA; campos de cada regime no SAF-T.

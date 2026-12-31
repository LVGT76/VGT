---
title: "VGT Facturação — Manual do utilizador"
---

# 1. Primeiros passos

1. **Abrir o programa.** Faça duplo clique no VGT (ou em `INICIAR-WINDOWS.bat`). Na primeira vez aparece o ecrã de instalação: indique o NIF, o nome, a morada e a cidade da empresa e crie o utilizador administrador, com uma palavra-passe de pelo menos 8 caracteres.
2. **Entrar.** Escreva o utilizador e a palavra-passe e carregue em **Confirmar**.
3. **Completar a empresa.** *Configurações > Dados da empresa*: código postal, e-mail, telefone, município e bairro. Em *Dados bancários* acrescente as contas que quer ver impressas nas facturas.
4. **Criar as séries.** *Cadastros > Séries*: uma série por tipo de documento e por ano (por exemplo FT 2026).
5. **Registar produtos e clientes**, um a um ou importando de Excel (*Configurações > Importar / migração de dados*).

O painel inicial mostra ainda uma lista de «Primeiros passos» que desaparece quando estiver tudo feito.

# 2. Emitir documentos

- **Novo documento:** botão **+** no topo, ou *Facturas*, *Proformas*, *Orçamentos*, *Notas de débito*. Escolha o tipo, o cliente, junte os itens e carregue em **Emitir**.
- **Rascunhos:** pode guardar um documento por acabar e continuar mais tarde.
- **Um documento emitido não se altera nem se apaga.** Para corrigir, emite-se uma **nota de crédito** (anulação ou rectificação, com motivo) a partir do documento.
- **Recibos:** abra a factura e carregue em «Emitir recibo» para registar um pagamento.
- **Imprimir ou enviar:** em cada documento há PDF (A4) e envio por e-mail.
- **Orçamento para factura:** abra o orçamento ou a proforma e escolha «Converter em factura» (ou «em factura/recibo»). O programa avisa se faltar stock.

# 3. Caixa

O menu *Caixa* é para vendas rápidas ao balcão. No fim do dia, com «Fechar a caixa», o programa soma o que entrou, as devoluções em dinheiro e o que deve existir em caixa. Quem tem o perfil **Caixa** só vê os seus próprios documentos.

# 4. Stock e compras

- Marque o produto como «controla stock» para o programa descontar as vendas.
- Em *Cadastros > Fornecedores* e *Compras* regista as entradas de mercadoria (e o custo), o que permite ver a **margem** nos Relatórios.
- *Cadastros > Stock* mostra as quantidades e os alertas de stock baixo (o sino no topo).

# 5. Relatórios, SAF-T e AGT

- *Relatórios*: vendas, por produto, por cliente, IVA e margem. *Fecho do mês* e *Extracto de vendas (PDF)* para entregar ao contabilista.
- *Exportar SAF-T*: escolha o ano e o mês, descarregue o ficheiro e use «Validar contra o XSD» para verificar a estrutura.
- *AGT e contingência*: mostra os documentos por comunicar. **Os documentos devem ser comunicados à AGT nas 24 horas seguintes à emissão.** Depois de 60 dias sem comunicar, o programa bloqueia novas emissões.
- Enquanto o programa não tiver número de validação da AGT, aparece o aviso a vermelho e os documentos não têm validade fiscal.

# 6. Utilizadores e perfis

| Perfil | O que pode fazer |
|---|---|
| Administrador | Tudo, incluindo utilizadores, dados da empresa e dados bancários |
| Operador | Emitir e consultar documentos, clientes, produtos |
| Caixa | Vender no caixa e ver os seus documentos |
| Contabilista | Consultar, relatórios e SAF-T; não emite |

# 7. Cópias de segurança

O programa faz cópias automáticas. Em *Configurações > Empresas e cópias* encontra a «Cópia de segurança» e a indicação de onde ficam as cópias. **Guarde uma cópia fora do computador** (pen USB ou nuvem) pelo menos uma vez por semana.

# 8. Problemas frequentes

- **O programa diz «não foi possível falar com o programa»:** a janela do VGT fechou. Abra-o de novo.
- **Depois de uma actualização aparece um erro no Painel:** feche o VGT completamente e abra-o outra vez.
- **Esqueci a palavra-passe:** outro administrador pode criar uma nova em *Utilizadores*. Se for o único, contacte o suporte.
- **Suporte:** _(contacto e horário a preencher pela empresa)_

## Avenças, conta corrente e vencimento

**Condições de pagamento:** ao criar uma factura pode escolher o prazo (dias). A data de vencimento aparece no documento e as facturas vencidas ficam assinaladas.

**Conta corrente:** em Relatórios ▸ Conta corrente (ou no cartão do cliente) vê o extracto do cliente e pode descarregá-lo em PDF.

**Avenças:** em Cadastros ▸ Avenças define serviços facturados periodicamente. Quando chega a data, o Painel avisa e o botão "Emitir" cria a factura. O programa nunca emite sem confirmação. Para alterar uma avença, desactive-a e crie outra.

## Retenções, categorias e Painel

**Mapa de retenções:** Relatórios ▸ Mapa de retenções na fonte lista, por período, os documentos com retenção e o total retido. Pode descarregar em CSV para o Excel.

**Categorias e marcas:** na ficha do produto pode indicar categoria e marca. O relatório «Vendas por categoria e marca» agrupa as vendas por essa classificação.

**Painel:** mostra o Top 5 de produtos e de clientes do mês e a facturação mensal por tipo de documento.

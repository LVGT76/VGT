# Análise técnica do VGT (Fase 23)

Data: 24-12-2026. Código: ~6 600 linhas (Python + um ficheiro de interface).

## Como foi feita
- Ferramentas automáticas: ruff (erros e boas práticas), bandit (segurança), pip-audit (dependências), coverage.
- Revisão independente do código por outro agente, que tentou quebrar o isolamento entre empresas, os perfis e a interface.
- Testes de propriedades (hypothesis): centenas de documentos aleatórios, a verificar impostos por excesso, totais, descontos e retenções.
- Percurso automático pela interface com 3 perfis (administrador, caixa, contabilista) em todos os ecrãs.

## Resultado
- Cobertura dos testes: 92 % das linhas. Menos cobertos: envio de e-mail (54 %), lançador (65 %, a parte da janela), cópias de segurança (79 %).
- Isolamento entre empresas: testado em todos os pontos de acesso por identificador. Nenhuma fuga encontrada.
- Interface: nenhum erro de JavaScript e nenhum texto corrompido em nenhum ecrã, para os três perfis. O texto vindo dos utilizadores é sempre escapado.
- Cálculo: imposto por excesso, linha a linha, soma dos totais e desconto global respeitam as regras em todos os casos testados.
- bandit: SHA-1 em `crypto.py` é exigido pelo formato da AGT; `0.0.0.0` só com `--lan` (aviso já existente). Nada a corrigir.

## Problemas encontrados e corrigidos
1. Gravação a terminar depois da resposta (corrigido na Fase 22).
2. Sem limite de tentativas de login: agora 8 falhas em 15 minutos bloqueiam o utilizador (resposta 429).
3. Tentativas falhadas não ficavam no registo de auditoria (a transacção era desfeita): agora ficam.
4. Não havia «Sair» no servidor: a sessão continuava válida 12 h. Agora há `/api/logout`; sessões expiradas são apagadas no login.
5. A caixa via a lista de todos os documentos da empresa e o resumo de qualquer cliente: agora só vê os seus.
6. A caixa e o contabilista não conseguiam mudar a própria palavra-passe: já conseguem (só a própria, com a actual).
7. Folhas CSV podiam executar fórmulas no Excel (nome de cliente a começar por `=`): agora são neutralizadas.
8. Linhas sem produto/linha original davam erro 500: agora 400 com mensagem clara.
9. Ecrãs não permitidos ao perfil mostravam erros: agora voltam ao ecrã inicial do perfil.

## Não alterado, para decidir
- Impressões feitas pelo contabilista contam como cópias (2.ª via). É o comportamento legal de uma impressão; fica assim.
- A caixa pode alterar o preço/desconto de uma linha ao facturar. Se não quiser, a restrição é simples de acrescentar.
- Nomes de utilizador são únicos em toda a instalação (permite saber se um nome existe noutra empresa).
- `/docs` e `/openapi.json` são públicos (listam as rotas, sem dados). Pode desligar-se para a venda.
- Biblioteca Pillow 13.0.0 tem um aviso de vulnerabilidade sem versão corrigida publicada à data. Voltar a verificar antes de vender.
- Um atacante com acesso ao computador inteiro lê o segredo das chaves (limite já documentado).

## Por testar (não foi possível aqui)
Windows, Mac, a janela própria (pywebview), o instalador, o workflow do GitHub, o envio real à AGT, a certificação.

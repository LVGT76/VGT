# Facturação (protótipo para certificação AGT)

## Arrancar (computador ou servidor)
    pip install -r requirements.txt
    uvicorn facturacao.app:create_app --factory --port 8000
    # abrir http://localhost:8000 e fazer a instalação (empresa + administrador)

Variáveis opcionais:
- `DATABASE_URL`  (por omissão `sqlite:///facturacao.db`; PostgreSQL: `postgresql+psycopg://...`)
- `FACT_KEYS_DIR` (por omissão `keys/`): chaves RSA do produtor, geradas na primeira execução. **Guardar e copiar em segurança.** A chave privada nunca sai do servidor; a pública (`*.pub.pem`) é a que se envia à AGT no registo do software.
- `SOFTWARE_VALIDATION_NUMBER`: número de certificação atribuído pela AGT. Enquanto estiver vazio, todos os documentos saem marcados «sem validade fiscal».

## Variáveis de ambiente
| Variável | Para quê |
|---|---|
| `DATABASE_URL` | Base de dados (por omissão SQLite `facturacao.db`) |
| `FACT_KEYS_DIR` | Pasta das chaves do produtor (por omissão `keys`) |
| `FACT_KEY_PASSPHRASE` | Cifra as chaves privadas em repouso. Guarde-a à parte; sem ela as chaves não abrem |
| `SOFTWARE_VALIDATION_NUMBER` | Número de validação da AGT (só depois da certificação) |
| `SOFTWARE_PRODUCER_NIF`, `SOFTWARE_PRODUCER_NAME` | NIF e nome de quem produz o software (vão no cabeçalho do SAF-T) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | Envio de documentos por e-mail (opcional) |
| `AGT_AUTO_SECONDS` | Liga o envio automático à AGT (intervalo base em segundos, ex.: 60) |
| `ENFORCE_AGT_BLOCK=1` | Liga o bloqueio de emissão aos 60 dias sem comunicar com a AGT |
| `AGT_BASE_URL`, `AGT_AUTH_TOKEN` | Endereço e credencial do ambiente da AGT (fornecidos pela AGT) |

## PostgreSQL
`DATABASE_URL=postgresql+psycopg2://utilizador:senha@servidor/base` (as tabelas e os triggers criam-se no arranque). Testar: `python scripts/testar_postgresql.py`.

## Cópias de segurança
Na aplicação (Empresas e cópias) ou `python -m facturacao.backup make <pasta>`. Restaurar: `python -m facturacao.backup restore <zip> <db> <pasta_chaves>`. Agende-a e guarde-a fora da máquina.

## Testes
    pip install -r requirements-dev.txt   # só para correr os testes
    pytest

## O que falta antes de poder vender
Ver `NOTAS.md`: testar a ligação à AGT real (URL e credenciais em `AGT_BASE_URL` e `AGT_AUTH_TOKEN`), validar o SAF-T contra o XSD, ligar o bloqueio aos 60 dias (`ENFORCE_AGT_BLOCK=1`), cifra das chaves em repouso e a própria certificação.

## Windows (modo simples)
1. Instalar o Python em python.org/downloads (marcar «Add python.exe to PATH»).
2. Extrair o zip, abrir a pasta `facturacao-core` e fazer duplo clique em `Iniciar.bat`.
3. O navegador abre em http://localhost:8000. Não fechar a janela preta enquanto usar o programa.


## Instalação
Ver `INSTALACAO.md`: executável local (Windows 32/64 e Mac, funciona sem internet) ou website próprio com Docker.

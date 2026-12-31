# Como instalar (um servidor por cliente)

Há duas formas, com o mesmo programa e a mesma interface (abre sempre num browser):

## A. No computador do cliente (funciona sem internet)
1. Obter o executável do sistema do cliente (secção «Como gerar os executáveis»).
2. Duplo clique em `Facturacao` / `Facturacao.exe`. Abre o browser em `http://localhost:8000`. **A janela preta tem de ficar aberta.**
3. Primeira vez: instalar a empresa (NIF, nome, administrador).
4. Vários computadores no escritório: um deles corre `Facturacao --lan`; os outros abrem `http://<IP-desse-computador>:8000`. Na rede local não há HTTPS: usar só em rede de confiança, e talvez seja preciso permitir a porta 8000 na firewall.
5. Dados: pasta do utilizador (`%LOCALAPPDATA%\Facturacao` no Windows, `~/Library/Application Support/Facturacao` no Mac). Uma **cópia de segurança por dia** fica em `copias/` (30 dias); `--copias D:\Copias` faz uma segunda cópia (disco externo). **Guarde cópias fora do computador.**
6. Restaurar: `Facturacao --restaurar copia.zip` (numa instalação vazia).
7. Sem internet: facturar continua. Os documentos ficam por comunicar à AGT e seguem sozinhos quando a ligação voltar; o painel avisa dos atrasos de 24 h e do limite de 60 dias. (Comunicação com a AGT: depende de a AGT fornecer os acessos; ver NOTAS.md.)

## B. Website do cliente (servidor próprio na internet)
Num servidor Linux com Docker e um domínio apontado para ele:
```
cd website
cp env.exemplo .env       # preencher DOMINIO e as duas palavras-passe
docker compose up -d --build
```
Dá HTTPS automático (Caddy) e PostgreSQL. Cópias: pôr `website/copia-diaria.sh` no cron. **Nunca foi construído nem testado com Docker** (o ambiente de desenvolvimento não tem Docker): esperar acertos no primeiro uso.

## Como gerar os executáveis
O PyInstaller só gera para o sistema em que corre.
- Windows: instalar o Python (64 bit para 64 bit; **32 bit** para um executável de 32 bit) e correr `packaging\build-windows.bat` → `dist\Facturacao.exe`.
- Mac: `packaging/build-mac.sh` → `dist/Facturacao` (Intel ou Apple Silicon conforme o Mac).
- Automático: `.github/workflows/instaladores.yml` constrói os quatro (Windows 64, Windows 32, Mac Intel, Mac Apple Silicon) quando o projecto está no GitHub.

## Limites a conhecer
- Verificado: o executável de **Linux** foi gerado e testado (arranque, instalação, documento, PDF, SAF-T, cópia diária). **Windows e Mac nunca foram construídos nem testados.**
- Versões mínimas (por confirmar): Python 3.13 exige Windows 10 ou superior; Windows 7/8 e XP não são suportados. 32 bit só se todas as bibliotecas tiverem versão de 32 bit (por confirmar no primeiro build).
- Sem assinatura digital, o Windows (SmartScreen) e o Mac (Gatekeeper) avisam que o programa é de origem desconhecida. Para vender é preciso um certificado de assinatura de código (Windows) e conta Apple Developer (Mac).
- O executável tem cerca de 125 MB.
- A pasta de dados guarda também o segredo que cifra as chaves (e as cópias levam-no, para poder restaurar): protege contra copiar só a pasta de chaves, não contra quem tenha o computador inteiro.

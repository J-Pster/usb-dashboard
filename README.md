# usb-dashboard

Dashboard de sistema em modo kiosk, feito em Electron, que roda em tela cheia na
telinha USB secundaria (960x640) e mostra um HUD com CPU, RAM, GPU, processos,
Claude/Anthropic, tarefas do Linear, tempo codando (WakaTime) e saude do
projeto no Sentry, em 4 paginas que alternam sozinhas. Tema muda pra uma
paleta escura fora do horario comercial.

A janela abre sem moldura, sempre no topo, tema retro modernizado (inspirado
no Macintosh classico, com cor) e fontes grandes, porque a tela e pequena e a
leitura e feita a distancia. O sistema visual completo esta documentado em
[`DESIGN.md`](./DESIGN.md).

---

## Requisitos

- Windows 11 (o app funciona em outros sistemas, mas a deteccao da telinha e os
  dados de GPU foram calibrados nesta maquina)
- Node.js 18+ (testado com v24)
- Opcional: `nvidia-smi` no PATH, para o widget de GPU. Sem ele o widget mostra
  "indisponivel" e o resto continua funcionando normalmente.
- Opcional: uma API key do Linear, para o widget de tarefas (ver secao
  ["Widget do Linear"](#widget-do-linear-configuracao) abaixo). Sem ela o
  widget mostra "indisponivel" com a instrucao de como configurar.
- Opcional: uma API key do WakaTime em `~/.wakatime.cfg` (o mesmo arquivo que
  extensoes de editor/o plugin do Claude Code ja usam). Sem ele, "indisponivel".
- Opcional: o CLI `sentry` (oficial) instalado, autenticado e no PATH, pra o
  widget de saude do projeto. Sem ele, "indisponivel" -- nao gerenciamos
  nenhuma key do Sentry no app, so chamamos o CLI ja logado.

## Como rodar

Duplo-clique em `start-dashboard.bat` (instala dependencias na primeira vez,
se preciso, e sobe o app). Ou, pelo terminal:

```bash
npm install
npm start
```

Scripts disponiveis:

| Script                   | O que faz                                                                 |
| ------------------------ | ------------------------------------------------------------------------- |
| `npm start`              | Modo kiosk: abre sem moldura na telinha USB (ou janela normal se nao achar) |
| `npm run start:dev`      | Igual ao `start`, mas ja abre o DevTools                                   |
| `npm run start:windowed` | Forca janela normal no monitor principal, para desenvolver sem a telinha    |
| `npm run dist`           | Empacota um `.exe` portatil com `electron-builder` (ver secao [Empacotamento](#empacotamento)) |

### Atalhos de teclado

Como a janela nao tem moldura, os atalhos sao a unica forma de controlar o app:

- `Esc` ou `Ctrl+Q` - fecha o app
- `Ctrl+Shift+I` - abre/fecha o DevTools
- `F5` ou `Ctrl+R` - recarrega a interface
- `Espaco` - pausa/retoma a rotacao automatica de paginas
- `Seta esquerda` / `Seta direita` - navega manualmente entre paginas (reinicia
  o cronometro daquela pagina, entao ela nao pula sozinha logo em seguida)

---

## Estrutura

```
src/
  main/                     processo main (unico lugar com acesso a Node/SO)
    main.js                 janela kiosk, IPC, atalhos, reposicionamento, recuperacao de crash
    config.js               bounds da telinha, caminhos e intervalos de coleta
    channels.js             nomes dos canais IPC (fonte da verdade)
    display.js              localiza a telinha entre os monitores
    logger.js               log no console + arquivo (com rotacao)
    metrics-hub.js          roda os collectors e empurra os dados ao renderer
    collectors/
      index.js              registro dos collectors
      system.js             CPU + RAM + temperatura (systeminformation)
      gpu.js                GPU (nvidia-smi)
      processes.js          contagem de processos (systeminformation)
      claude-usage.js       le o cache de uso do Claude
      linear.js             tarefas atribuidas no Linear (API do Linear)
      wakatime.js           tempo codando hoje (API do WakaTime)
      sentry.js             issues/alertas/crons/feedback (CLI `sentry`)
  preload/
    preload.js              contextBridge: expoe apenas getSnapshot/onUpdate
  renderer/
    index.html              estrutura da pagina, container de paginas e ordem dos scripts
    styles.css              tema retro modernizado do HUD (ver DESIGN.md)
    app.js                  registro de widgets, paginas, grid, distribuicao dos dados
    widgets/                um arquivo por widget
```

### Seguranca

O renderer roda com `contextIsolation: true`, `nodeIntegration: false` e
`sandbox: true`. Ele nao tem `require`, `fs` nem `process`: recebe apenas
objetos JSON prontos pelo canal IPC exposto no preload. Toda leitura de sistema
acontece no processo main.

---

## Como a telinha e detectada

O indice do monitor no array do Windows muda entre boots (depende de qual
display sobe primeiro), entao o app **nunca** usa indice fixo. Em vez disso,
`src/main/display.js` procura o monitor comparando com o alvo definido em
`src/main/config.js`:

```js
const TARGET_DISPLAY = { x: 528, y: 1440, width: 960, height: 640 };
```

A busca acontece em tres niveis, do criterio mais forte para o mais fraco:

1. **Posicao + resolucao** batem (com tolerancia de 40px na posicao).
2. Apenas a **resolucao** bate, ou seja, a telinha foi movida no arranjo de
   monitores do Windows.
3. Nada bate: o app abre numa **janela normal** centrada no monitor principal,
   com moldura e redimensionavel. Ele nao quebra se a telinha estiver desligada.

Se voce trocar de telinha, basta ajustar `TARGET_DISPLAY`. Para descobrir os
bounds novos, rode `npm run start:windowed`: quando o alvo nao e encontrado, o
app imprime no console a lista completa de monitores detectados.

O app tambem escuta `display-added`, `display-removed` e
`display-metrics-changed`: se a telinha USB for desconectada e reconectada, a
janela volta sozinha para a posicao certa.

---

## De onde vem o dado de uso do Claude

O app **nao** autentica na Anthropic e **nao** faz nenhuma chamada de rede. Ele
apenas le, a cada 30 segundos, o cache local mantido por outra ferramenta
(oh-my-claudecode):

```
C:\Users\<usuario>\.claude\claude-usage-cpe.cache.json
```

Formato esperado:

```json
{
  "fetchedAt": "2026-08-15T22:23:21+00:00",
  "windows": [
    { "label": "5-hour window", "percent": 3, "resets_at": "2026-08-16T02:59:59+00:00" },
    { "label": "Weekly", "percent": 1, "resets_at": "2026-08-22T16:59:59+00:00" }
  ]
}
```

O parse e defensivo:

- as janelas sao identificadas pelo campo `label` (`5-hour` / `week`), nunca pela
  posicao no array;
- arquivo inexistente, JSON truncado (o cache pode ser lido no meio de uma
  reescrita) ou campos faltando resultam em `--` na tela, sem derrubar o app;
- o cabecalho do card mostra ha quanto tempo o cache foi atualizado, e o card
  inteiro esmaece se o dado parar de chegar.

O caminho fica em `CLAUDE_USAGE_CACHE_PATH`, em `src/main/config.js`.

---

## Paginas e rotacao

A tela e pequena (960x640) e o grid da pagina principal (CPU, RAM, GPU,
processos, Claude) ja usa o espaco confortavelmente -- em vez de espremer mais
widgets ali, widgets novos podem declarar `page: 'algum-id'` (ver Linear
abaixo) e ganham a propria pagina, que **alterna automaticamente** com as
outras.

Como funciona:

- Cada `page` distinta vira um grid proprio, criado a primeira vez que um
  widget declara essa `page`. Widgets sem `page` caem na pagina `'main'`.
- **Cada pagina fica visivel por um tempo proprio**, nao um intervalo fixo
  igual pra todas: `main` (5 widgets, mais coisa pra ler) fica 12s; `tasks`
  (Linear), `coding` (WakaTime) e `errors` (Sentry) ficam 4-6s cada. Os
  valores ficam em `PAGE_DURATIONS_MS`, em `src/renderer/app.js` -- uma
  pagina sem entrada ali cai no `DEFAULT_PAGE_DURATION_MS`.
- **Todos os widgets continuam recebendo updates o tempo todo**, mesmo na
  pagina que nao esta visivel -- so a exibicao e escondida (`display: none`).
  Ao rotacionar de volta pra uma pagina, o dado ja esta atualizado.
- Os pontinhos na barra superior (`#page-dots`) mostram quantas paginas
  existem e qual esta ativa. Com uma pagina so, os pontos ficam escondidos e
  nada roda (nao ha por que alternar entre uma coisa so, nem faz sentido
  registrar os atalhos de navegacao).
- `Espaco` pausa/retoma a rotacao automatica (aparece um icone de pausa na
  barra superior); `Seta esquerda`/`Seta direita` navegam manualmente e
  reiniciam o cronometro da pagina pra qual voce foi.

---

## Widget do Linear (configuracao)

O widget "LINEAR" mostra quantas issues estao atribuidas a voce no Linear (e
quantas estao "em progresso" vs paradas em backlog/todo). E o **unico**
collector que faz chamada de rede de verdade -- todos os outros so leem
sensores locais ou um arquivo em disco.

Pra ativar, escolha uma das tres opcoes (a chave nunca fica hardcoded nem
commitada -- `.env` e `config.local.json` estao no `.gitignore`):

**Opcao A - arquivo `.env`** (mais simples, recomendada):

1. Copie `.env.example` para `.env` (na raiz do projeto).
2. Preencha `LINEAR_API_KEY` com uma [Personal API Key](https://linear.app/settings/api)
   gerada em Linear -> Settings -> Security & access -> API.

O app carrega `.env` sozinho na inicializacao (via `dotenv`, ver `main.js`).

**Opcao B - variavel de ambiente** (util pra rodar via `start-dashboard.bat`
sem depender de arquivo):

```
setx LINEAR_API_KEY "lin_api_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
```

(`setx` grava permanentemente no usuario do Windows; feche e reabra o
terminal/atalho depois, pra ele pegar a variavel nova. Tem prioridade sobre o
`.env`.)

**Opcao C - arquivo local:**

1. Copie `config.local.example.json` para `config.local.json` (na raiz do projeto).
2. Preencha `linearApiKey` com uma [Personal API Key](https://linear.app/settings/api)
   gerada em Linear -> Settings -> Security & access -> API.

Sem nenhuma das duas, o card **nao** mostra "indisponivel": mostra dado de
exemplo (mock, marcado como "dado de exemplo" no cabecalho do card), pra dar
pra ver o widget funcionando (layout, cor, nivel de alerta) antes de
configurar uma chave de verdade. So erro de verdade (chave configurada mas
invalida, falha de rede) cai em "indisponivel" com o motivo.

---

## Widget do WakaTime (configuracao)

Mostra tempo codando hoje (destaque grande) + as linguagens e projetos mais
usados no dia. Le a API key do arquivo de config **padrao** do proprio
WakaTime:

```
~/.wakatime.cfg
```

O mesmo arquivo que a extensao do editor e o plugin `claude-code-wakatime`
(se instalado) ja usam -- se voce ja tem WakaTime configurado nesta maquina
pra qualquer outra ferramenta, esse widget funciona sem nenhum passo extra.
Sem o arquivo/chave, "indisponivel" com o caminho esperado no motivo.

Collector consulta a cada 2 minutos (`INTERVALS.wakatime`).

---

## Widget do Sentry (configuracao)

Mostra 4 numeros (issues abertas / alertas configurados / cron monitors /
feedback de usuario) + as issues nao resolvidas mais recentes do projeto.

Diferente do Linear e do WakaTime, **nao ha nenhuma API key gerenciada pelo
app**. O collector spawna o CLI oficial `sentry` (como o widget de GPU spawna
`nvidia-smi`) -- ele ja cuida da propria autenticacao OAuth localmente. Pra
esse widget funcionar:

1. O CLI `sentry` instalado e no PATH.
2. Autenticado (`sentry auth status` pra conferir; `sentry auth login` se
   precisar).

Org e projeto tem default (`bidchex` / `bidchex-backend`, em `src/main/config.js`),
sobrescrevivel em `config.local.json`:

```json
{ "sentryOrg": "sua-org", "sentryProject": "seu-projeto" }
```

Sem o CLI ou sem auth, "indisponivel" com o motivo. Alertas/crons/feedback
sao "bonus": se um endpoint especifico falhar, so aquele numero vira `--`, o
resto do card continua funcionando (mesmo padrao da temperatura da CPU).

Collector consulta a cada 2 minutos (`INTERVALS.sentry`) -- e o mais pesado
dos collectors (spawna um CLI ate 4 vezes por ciclo), mas ainda assim
irrelevante num intervalo de minutos.

---

## Tema noturno

Fora do horario definido em `NIGHT_START_HOUR`/`NIGHT_END_HOUR` (padrao:
21h-7h), em `src/renderer/app.js`, o `<body>` ganha a classe `theme-night`,
que troca só as 3 variáveis de cor base (`--cream`/`--paper`/`--ink`) em
`styles.css` -- todo o resto do tema (cores de acento por widget, layout)
usa essas variáveis por referência, então o tema inteiro se re-tinge sozinho.
Checado a cada minuto.

O collector consulta a API a cada 2 minutos (`INTERVALS.linear` em
`src/main/config.js`) -- dado de tarefa nao muda segundo a segundo, e isso
evita bater na API do Linear sem necessidade.

---

## Logs

O terminal continua recebendo os mesmos logs de sempre, mas agora eles tambem
vao para um arquivo, porque a telinha roda por dias sem ninguem olhando o
terminal:

```
%APPDATA%\usb-dashboard\logs\app.log
```

Rotacao simples: quando esse arquivo passa de ~2MB, vira `app.log.1` e um
`app.log` novo comeca. Ve `src/main/logger.js`.

---

## Robustez de execucao longa (`watchdog.js`)

A telinha roda por dias sem ninguem olhando, entao alem do log em arquivo
existe `src/main/watchdog.js`, cobrindo os cenarios que `uncaughtException` e
o Task Scheduler sozinhos nao cobrem:

- **Crash nativo do processo main** (segfault, nao um erro de JS): o
  `crashReporter` do Electron e ligado com `uploadToServer: false` -- os
  minidumps ficam so em disco, em `app.getPath('crashDumps')`
  (`%APPDATA%\usb-dashboard\Crashpad` no Windows). No boot seguinte, se
  houver dump das ultimas 24h, o app.log ganha um aviso apontando a pasta.
- **Processo travar sem sair** (deadlock, loop infinito): um heartbeat e
  gravado a cada 30s em `%APPDATA%\usb-dashboard\watchdog-state.json`. No
  boot seguinte, se o arquivo mostrar que a sessao anterior nao saiu de forma
  limpa, o app.log registra ha quanto tempo o heartbeat parou de bater.
- **GPU process caindo** (deixaria a telinha preta sem nenhum log): o app
  escuta `child-process-gone` (evento que `render-process-gone` nao cobre) e
  recarrega a janela quando o tipo e `GPU`.
- **Loop de crash rapido**: se `uncaughtException`/`unhandledRejection`
  disparar de novo dentro de 30s de uma saida anormal anterior, o contador
  `crashStreak` (persistido no mesmo `watchdog-state.json`) sobe. A partir de
  3 quedas rapidas seguidas, o auto-relaunch desiste (evita loop infinito
  consumindo CPU) e so loga o motivo -- o Task Scheduler ainda cobre o
  proximo logon. Depois de alguns minutos de pe sem cair, o contador zera.
- **Leak de memoria lento**: a cada 5 minutos, `app.getAppMetrics()` soma a
  memoria de todos os processos (main + renderer + GPU); acima de 500MB,
  loga aviso.
- **Relaunch preventivo diario** (4h da manha, horario local): `app.relaunch()`
  + `app.exit()` numa janela de uso minimo, pra nao deixar um leak pequeno
  acumular por dias seguidos. Conta como saida limpa, nao afeta o `crashStreak`.

Todas as constantes (limiar de memoria, hora do relaunch, janela de crash
rapido etc.) ficam em `WATCHDOG` no `src/main/config.js`.

---

## Empacotamento

```bash
npm run dist
```

Gera dois formatos em `dist/`, via `electron-builder`:

- `dist\win-unpacked\USB Dashboard.exe` -- pasta com o app ja descompactado.
  **E este o alvo usado pro inicio automatico** (ver secao abaixo): abre na
  hora, sem autoextracao.
- `dist\usb-dashboard-portable.exe` -- `.exe` unico e portatil (sem
  instalador, sem admin), util pra copiar pra outra maquina. Ao rodar, ele se
  autoextrai pra uma pasta nova em `%TEMP%` a CADA execucao -- por isso nao e
  usado no inicio automatico: alem de mais lento, um antivirus pode escanear
  (e as vezes atrasar/bloquear) um executavel novo em `%TEMP%` a cada boot,
  de um jeito que nao acontece com um `.exe` parado sempre no mesmo lugar.

A config do build fica em `package.json` -> `"build"`. Nao ha assinatura de
codigo nem auto-update configurados -- e um `.exe` simples pra uso pessoal
nesta maquina.

### `config.local.json` (segredos) depois de empacotado

O `files` do build (`package.json`) so inclui `src/**` e `package.json` --
`config.local.json` (chave do Linear etc.) nunca vai pro `app.asar` de
proposito, pra nunca vazar segredo num `.exe` distribuido. Empacotado, o app
procura `config.local.json` ao lado do `.exe` de verdade, nao mais na raiz do
projeto:

- rodando via `win-unpacked`: coloque `config.local.json` dentro de
  `dist\win-unpacked\` (mesma pasta do `USB Dashboard.exe`).
- rodando via `usb-dashboard-portable.exe`: coloque `config.local.json` ao
  lado do `.exe` portable (ex: direto em `dist\`) -- o electron-builder
  exporta `PORTABLE_EXECUTABLE_DIR` apontando pra essa pasta estavel, mesmo
  o app rodando de dentro do `%TEMP%`.

Em dev (`npm start`), continua sendo lido da raiz do projeto, como sempre.

---

## Como adicionar um widget novo

Os widgets sao independentes: cada um tem o proprio arquivo e o proprio ritmo de
atualizacao. Adicionar um widget novo nao encosta nos existentes.

### 1. Se o dado ainda nao existe, crie um collector

`src/main/collectors/whatsapp.js`:

```js
const whatsappCollector = {
  id: 'whatsapp',          // vira o "source" do widget
  intervalMs: 10000,       // ritmo proprio deste collector
  async collect() {
    // devolva um objeto simples e serializavel
    return { available: true, unread: 3 };
  }
};

module.exports = { whatsappCollector };
```

Registre em `src/main/collectors/index.js`, adicionando-o ao array `collectors`.

Regras do contrato:

- `collect()` nao deve lancar para erros esperados; devolva
  `{ available: false, reason: '...' }` para a UI mostrar "indisponivel";
- excecoes inesperadas sao capturadas pelo `MetricsHub`, que loga e mantem o
  loop vivo;
- cada collector roda em seu proprio ciclo encadeado, entao um collector lento
  nao atrasa os outros nem se acumula.

### 2. Crie o widget

`src/renderer/widgets/whatsapp.js`:

```js
(function () {
  const { utils } = window.Dashboard;
  let value;

  window.Dashboard.registerWidget({
    id: 'whatsapp',
    title: 'WHATSAPP',
    source: 'whatsapp',    // id do collector
    page: 'main',          // opcional: agrupa numa pagina (default 'main'); ver "Paginas e rotacao"
    span: 1,               // 1 = meia largura, 2 = linha inteira
    accent: '#25d366',     // cor do widget
    staleAfterMs: 30000,   // opcional

    // monta o DOM uma unica vez
    mount(body, ui) {
      value = ui.createBigValue('novas');
      body.appendChild(value.el);
    },

    // recebe cada payload novo
    update(data, ctx) {
      value.set(utils.formatCount(data && data.unread));
      ctx.setNote(data && data.available ? '' : 'indisponivel');
      ctx.setLevel(data && data.unread > 0 ? 'warn' : 'ok');
    }
  });
})();
```

### 3. Inclua o script em `src/renderer/index.html`

```html
<script src="widgets/whatsapp.js"></script>
```

Pronto. O grid se ajusta sozinho (2 colunas, linhas de altura igual).

### Recursos disponiveis para o widget

`window.Dashboard.ui`:

- `el(tag, className, text)` - cria um elemento
- `createBar()` - barra de progresso, devolve `{ el, set(percent) }`
- `createBigValue(unit)` - numero grande com unidade, devolve `{ el, set(text) }`
- `createSparkline(pointCount)` - mini-grafico de historico em blocos, devolve
  `{ el, push(percent) }` (cada chamada entra pela direita, empurra o resto)

`window.Dashboard.utils`:

- `formatGB`, `formatPercent`, `formatCount`
- `formatClockTime(iso)`, `formatCountdown(iso)`, `parseDate(iso)`
- `levelFor(percent, warnAt, criticalAt)` - devolve `'ok' | 'warn' | 'critical'`

O `ctx` recebido no `update` tem `setLevel(level)` (muda a cor de alerta do card)
e `setNote(texto)` (texto auxiliar no cabecalho).

---

## Iniciar junto com o Windows

Ja configurado via **Tarefa Agendada** (Task Scheduler), nao mais atalho na
pasta Startup -- atalhos em `shell:startup` mostraram-se pouco confiaveis
(Windows as vezes simplesmente nao dispara o item no boot/logon, sem erro
nenhum registrado). A tarefa `usb-dashboard` roda com gatilho "ao fazer
logon" (usuario `joaop`), com 15s de delay pra dar tempo do driver da telinha
USB subir, e aponta pro **`dist\win-unpacked\USB Dashboard.exe`**, gerado por
`npm run dist` -- ver secao [Empacotamento](#empacotamento).

**Por que `win-unpacked` e nao o `.exe` portable:** o build tambem gera
`dist\usb-dashboard-portable.exe`, mas esse formato se autoextrai pra uma
pasta nova em `%TEMP%` a cada execucao. Isso ja causou inicio automatico
falhando silenciosamente (sem erro no Task Scheduler, `LastTaskResult`
aparentando sucesso, mas o app nunca aparecendo na telinha) -- provavelmente
antivirus/SmartScreen escaneando um executavel novo em `%TEMP%` logo no
logon, antes do resto do sistema estar totalmente de pe. `win-unpacked` roda
sempre do mesmo lugar, sem extrair nada, entao nao tem esse problema.

Pra ver/editar a tarefa: `Win+R` -> `taskschd.msc` -> Biblioteca do
Agendador de Tarefas -> `usb-dashboard`. Pra trocar o alvo ou remover o
inicio automatico, edite ou apague a tarefa por la (ou via PowerShell:
`Get-ScheduledTask usb-dashboard | Unregister-ScheduledTask`).

Se gerar um build novo (`npm run dist` de novo depois de mudar o codigo), a
tarefa continua funcionando sem precisar reconfigurar nada -- ela aponta pro
caminho fixo `dist\win-unpacked\USB Dashboard.exe`, que o build sempre
sobrescreve no mesmo lugar. So lembre de copiar `config.local.json` de novo
pra dentro de `dist\win-unpacked\` se `npm run dist` tiver apagado a pasta
inteira antes de gerar (ver [`config.local.json` depois de
empacotado](#empacotamento)).

---

## Limitacoes e proximos passos

- **WhatsApp**: o widget de mensagens novas ainda nao existe -- WhatsApp Web
  nao-oficial tem risco de ban da conta, entao nao foi essa a rota escolhida.
  A estrutura de collector + widget + pagina propria ja esta pronta pra
  receber uma fonte de dados mais segura no futuro.
- **Contagem de processos**: no Windows o `systeminformation` nao classifica
  processos em ativos/dormindo (retorna zero), entao o card mostra so o total.
- **GPU**: apenas a primeira GPU NVIDIA e lida. Placas AMD/Intel nao sao
  suportadas (o widget mostra "indisponivel").
- **Temperatura da CPU**: depende de sensor exposto via WMI/ACPI. Em muitos
  desktops, sem software do fabricante da placa-mae instalado, isso vem vazio
  -- nesse caso o card so mostra as threads, sem o "°C".
- **Linear**: o widget conta issues atribuidas a voce (`viewer.assignedIssues`),
  nao o board do time inteiro. Sem chave configurada, mostra "indisponivel".
- **Empacotamento**: `npm run dist` gera um `.exe` portatil sem assinatura de
  codigo; o Windows/SmartScreen pode avisar "editor desconhecido" na primeira
  execucao.

---

## Licenca

[PolyForm Noncommercial 1.0.0](./LICENSE) -- uso livre para fins nao
comerciais (pessoal, estudo, pesquisa, organizacoes sem fins lucrativos). Uso
comercial requer licenca separada do autor.

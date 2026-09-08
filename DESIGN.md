# DESIGN.md — sistema visual do usb-dashboard

Este documento descreve o tema visual atual do dashboard: **retrô modernizado**,
inspirado no Macintosh clássico (System 6/7), mas sem ficar preso ao 1-bit
preto-e-branco da época. A ideia é manter a "cara de janela antiga" — bordas
grossas, sombra dura, barra de título — só que com cor, ícones e uma fonte
legível de longe, já que a telinha alvo é pequena (960x640) e fica sempre
ligada a distância do usuário.

Todo o tema vive em `src/renderer/styles.css`. Este arquivo é a explicação do
"porquê" por trás dele — se for mexer no visual, comece lendo aqui.

---

## Princípios

1. **Janela antiga, não tela antiga.** O que é "Mac clássico" aqui é a
   linguagem de janela (barra de título, borda grossa, close box implícito
   pela cor da barra, sombra dura), não a paleta 1-bit. Cor é bem-vinda.
2. **Sombra dura, nunca desfocada.** `box-shadow` é sempre um offset sólido
   (`4px 4px 0 0 var(--ink)`), sem blur. Isso é o que dá a sensação de
   "recorte"/ícone antigo em vez de UI moderna com profundidade suave.
3. **Cada widget tem uma cor própria.** A cor não é decoração aleatória: ela
   identifica o widget (mostarda = CPU, azul = RAM, coral = GPU, rosa =
   temperatura, roxo = Claude) e aparece consistentemente na barra de título,
   no ícone e na barra de progresso daquele card.
4. **Estados de alerta mudam a cor da barra de título**, não o card inteiro.
   Âmbar para `warn`, vermelho para `critical`. Isso é lido rápido à
   distância, que é o requisito real da telinha pequena.
5. **Sem gradiente suave, sem glassmorphism, sem blur.** Cores são chapadas.
   O único "gradiente" no tema é o `repeating-linear-gradient` usado pra
   simular o preenchimento em blocos da barra de progresso — que é um efeito
   de textura retrô, não um gradiente decorativo moderno.

---

## Paleta

Definida em `:root` no topo do `styles.css`.

| Token         | Valor      | Uso                                              |
| ------------- | ---------- | ------------------------------------------------- |
| `--cream`     | `#f6efdd`  | Fundo geral da janela (atrás dos cards)            |
| `--paper`     | `#fffaf0`  | Fundo do corpo de cada card                        |
| `--ink`       | `#1c1a17`  | Texto principal, bordas, contorno dos ícones       |
| `--ink-soft`  | `#4b4640`  | Texto secundário (rodapé dos widgets)              |
| `--ink-faint` | `#8a8378`  | Texto terciário (notas, timestamps)                |
| `--gold`      | `#e8c34a`  | Acento decorativo (ex: conector do ícone de RAM)   |
| `--red`       | `#d64545`  | Estado `critical`                                  |
| `--amber`     | `#e8a33d`  | Estado `warn`                                      |

### Cor de acento por widget

Cada widget define sua cor via `definition.accent` no JS (não no CSS — o
app.js aplica `card.style.setProperty('--accent', definition.accent)` no
card). O CSS só consome `var(--accent)` — nunca hardcoda a cor de um widget
específico.

| Widget          | Accent    | Arquivo                                   |
| ---------------- | --------- | ------------------------------------------ |
| CPU               | `#e8a33d` (mostarda) | `src/renderer/widgets/cpu.js`          |
| RAM               | `#4a90c4` (azul céu) | `src/renderer/widgets/memory.js`       |
| GPU               | `#e8593f` (coral)    | `src/renderer/widgets/gpu.js`          |
| Temperatura       | `#c45a8a` (rosa)     | `src/renderer/widgets/temperatures.js` |
| Claude (uso)      | `#6f5b9e` (roxo)     | `src/renderer/widgets/claude-usage.js` |
| Linear (tarefas)  | `#2f9e8f` (verde-azulado) | `src/renderer/widgets/linear.js`  |
| WakaTime          | `#3f7f5f` (verde musgo)   | `src/renderer/widgets/wakatime.js` |
| Sentry            | `#8a4a9e` (roxo)          | `src/renderer/widgets/sentry.js`  |

Ao criar um widget novo, escolha uma cor que ainda não esteja em uso na lista
acima, saturação e luminosidade parecidas com as existentes (chapada, não
pastel, não neon) pra manter a família visual.

---

## Tipografia

**Space Grotesk** (SIL Open Font License 1.1), vendorizada localmente em
`src/renderer/fonts/` — três pesos (`Regular` 400, `Medium` 500, `Bold` 700).
Ver `src/renderer/fonts/OFL.txt` para o texto completo da licença.

Por quê essa fonte: geométrica, com um quê "tech" retrô (usada bastante em
identidade visual de produtos de hardware/dev tools), mas totalmente legível
em tamanho grande a distância — ao contrário de uma fonte bitmap pixelada
(a primeira versão deste tema usava Silkscreen, uma fonte bitmap 8-bit, que
foi trocada por pedido explícito por ficar difícil de ler).

Carregada via `@font-face` local (`url('fonts/SpaceGrotesk-*.ttf')`), sem
CDN — o app não pode depender de rede em runtime. `font-display: block` evita
o "flash" de fonte do sistema antes da fonte carregar.

Não existe fallback estilizado: se o arquivo `.ttf` sumir, o CSS cai para
`'Segoe UI', system-ui, sans-serif` (ver `--font` em `:root`), que ainda é
legível, só perde o clima retrô.

---

## Anatomia de um widget

Cada widget (`.widget`) é desenhado como uma mini janela:

```
┌──────────────────────────────┐   <- .widget: borda 3px var(--ink),
│ [icone] TÍTULO          nota │   <- .widget__head: fundo var(--accent)
├──────────────────────────────┤
│                                │
│   64%                          │  <- .widget__body
│   ▓▓▓▓▓▓▓▓░░░░░░░              │  <- .bar / .bar__fill
│   detalhe do rodapé            │  <- .widget__footer
│                                │
└──────────────────────────────┘
     ↘ sombra dura 4px 4px 0 var(--ink)
```

- `.widget__head` é a "barra de título": fundo `var(--accent)`, borda inferior
  preta de 3px, texto branco com uma sombra de 1px pra continuar legível em
  qualquer accent.
- `.widget__icon` é um SVG inline de 22×22, definido no próprio arquivo do
  widget (campo `icon` no objeto passado a `registerWidget`), renderizado
  genericamente pelo `app.js` (`mountWidget`). O app não sabe o que é cada
  ícone — só injeta o markup.
- Cantos arredondados (`--radius: 12px`) e borda grossa (3px) nas bordas
  externas do card — o único lugar sem arredondamento é a barra de progresso
  (`--radius-sm: 6px`, mais discreta).
- `is-warn` / `is-critical` só trocam a cor de `.widget__head` e (no caso de
  `is-critical`) a cor da borda externa do card — nunca invertem o card
  inteiro nem mudam o layout.
- `is-stale` (dado parado) reduz `opacity` do card pra 0.5. É a única
  transformação "global" no card, porque significa "isso não é mais
  confiável", diferente de warn/critical que são "isso está alto".
- Ao **entrar** em `critical` (transição, não a cada update já crítico), a
  barra de título pisca uma vez (`widget-critical-pulse`, ~0.9s, opacidade
  1→0.35→1→0.35→1) — chama o olho de longe no momento exato em que o estado
  piora, sem virar poluição visual constante. Ver `triggerCriticalPulse()`
  em `app.js` e `.widget__head.is-pulse` em `styles.css`.

---

## Ícones

Todos os ícones são SVG inline (não arquivos `.svg` separados, não fonte de
ícones) escritos à mão em cada `widgets/*.js`, com esse padrão:

- `viewBox="0 0 24 24"`, formas geométricas simples (retângulos, círculo,
  linhas, um polígono no caso do sparkle do Claude) — nada de ícone
  fotorrealista ou com gradiente.
- Contorno preto (`stroke="#1c1a17"`) em quase toda forma, espessura
  `1.1`–`1.6`, imitando o contorno preto grosso dos ícones clássicos do
  Finder (Susan Kare) só que em vetor limpo em vez de bitmap.
- Preenchimento com a cor de acento do próprio widget — o ícone deve "casar"
  com a cor da barra de título dele.
- Zero dependência externa: o SVG é uma string JS injetada via `innerHTML`
  num `<span class="widget__icon">` (ver `mountWidget` em `app.js`). Como o
  markup é sempre escrito por nós (nunca vem de dado do usuário/rede), isso é
  seguro mesmo passando por `innerHTML`.

Pra criar um ícone novo: pense em 2–4 formas simples que a olho nu, em 22px,
ainda são identificáveis (chip = quadrado + pinos; RAM = barra horizontal +
dentes; GPU = retângulo + círculo de fan) e mantenha o mesmo contorno preto.

---

## Barra de progresso

`.bar` é o trilho (fundo `--cream`, borda 2.5px preta, cantos levemente
arredondados). `.bar__fill` preenche com `repeating-linear-gradient` de dois
tons do accent (o próprio accent + uma versão ~10% mais escura via
`color-mix(in srgb, var(--accent) 70%, black 10%)`), criando um efeito de
blocos verticais de 7–8px — um aceno ao visual "LED/VU-meter em blocos" de
painel antigo, sem precisar de imagem nem de segmentos reais no DOM.

`color-mix()` exige Chromium 111+; o Electron instalado neste projeto usa
Chromium bem mais novo (Electron 40), então não há fallback — se um dia o
Electron for baixado de versão, teste essa regra primeiro.

Em `is-warn`/`is-critical`, `.bar__fill` troca as cores do gradiente pro
âmbar/vermelho correspondente (ver seletores `.widget.is-warn .bar__fill` e
`.widget.is-critical .bar__fill`).

---

## Por que não tem sparkline/gráfico de histórico

A telinha física é pequena de verdade — na casa de 5×4cm reais, apesar dos
960×640px. Nessa densidade, qualquer elemento fino (uma linha de gráfico, uma
barrinha de poucos pixels de altura) é fisicamente ilegível de perto; só
sobra como ruído visual. Uma versão anterior deste tema tinha um mini-gráfico
de histórico em blocos (sparkline) embaixo da barra de CPU/RAM/GPU — foi
removido dos 3 widgets por esse motivo, e o espaço que ele ocupava virou
fonte maior no resto do card (ver "Escala de texto" abaixo).

O helper `ui.createSparkline()` continua existindo em `app.js` (documentado
no `README.md` como recurso disponível pro widget) com o CSS `.sparkline` /
`.sparkline__bar` ainda no lugar — se um dia isso rodar numa tela física
maior, é só voltar a usar. Nesta telinha, não use.

---

## Escala de texto (telinha física pequena)

Esse é o ponto mais importante deste documento: **a tela é pequena de
verdade** (uns 5×4cm), não só "pequena em pixels". Um tamanho de fonte que
parece perfeitamente legível olhando o código ou um monitor normal pode ser
ilegível na telinha real. Regra prática: se não tem certeza se algo vai dar
pra ler de perto, é grande demais errar pra cima.

Por isso, TODO texto que aparece nos cards — não só o número principal — usa
fonte grande:

| Elemento                            | Tamanho |
| ------------------------------------ | ------- |
| `.bigvalue__number` (CPU/RAM/GPU)    | 56px    |
| `.wakatime-hero__value` (hoje)       | 52px    |
| `.linear-stat__value` / `.sentry-stat__value` | 42–46px |
| `.usage__value` (% do Claude)        | 42px    |
| `.widget__footer` (detalhe embaixo)  | 21px    |
| `.linear-item__title` / `.sentry-item__title` | 20px |
| `.wakatime-project__name`            | 18px    |
| `.widget__title` (cabeçalho do card) | 17px    |
| `.linear-item__id`                   | 17px    |

Nada nos cards fica abaixo de ~14-15px (nem `.widget__note`/rótulos, que são
o texto mais discreto que existe no tema). Isso já rendeu retrabalho uma vez
(a primeira leva de widgets do WakaTime/Sentry saiu pequena demais e teve
que ser corrigida) — ao adicionar um widget novo, meça a folga real (ver
próxima seção) e comece grande; é bem mais barato encolher depois do que
descobrir tarde que ficou ilegível na telinha física.

---

## Tema noturno

`--cream`/`--paper`/`--ink` são as 3 únicas cores "estruturais" do tema —
todo o resto do CSS referencia essas variáveis (nunca um hex literal), então
trocar as 3 no `:root` já re-tinge o tema inteiro. É exatamente isso que
`body.theme-night` faz (ver `styles.css`): inverte claro↔escuro nessas 3,
mantém as cores de acento por widget intactas. `--head-ink` é a única cor de
texto que **não** muda entre os temas — ela existe porque o cabeçalho de todo
widget tem fundo colorido (`--accent`), então o texto precisa continuar claro
independente de dia ou noite; sem essa variável separada, o texto do
cabeçalho ficaria escuro-sobre-colorido no tema noturno (ilegível). A mesma
lógica vale pro selo de nível do widget do Sentry.

---

## Páginas e rotação

Quando um widget declara `page` (ver `README.md#páginas-e-rotação`), ele
ganha uma tela própria que alterna com as demais. Visualmente isso é só mais
um `.page` (mesmo `.grid` de sempre, reaproveitado) alternando `display` via
classe `.is-active` — nenhum CSS novo por página, o grid de 2 colunas já
existente é que dita o layout de qualquer página nova.

O único indicador de que existe mais de uma página são os pontinhos
(`.page-dots` / `.page-dot`) no centro da barra superior: um círculo vazado
(`--paper` sobre borda `--ink`) por página, preenchido (`--ink` sólido) na
página ativa — o mesmo vocabulário de "vazado vs. preenchido" que o
`topbar__dot` já usava. Com uma página só, o elemento fica com `hidden` e não
ocupa espaço.

Cada página fica visível por um tempo próprio (não um intervalo único pra
todas) — ver `PAGE_DURATIONS_MS` em `app.js`. Ao lado dos pontinhos, um ícone
de pausa (`.page-pause-icon`, duas barrinhas — mesma linguagem "bloco sólido"
do resto do tema, não um glifo de fonte) aparece quando a rotação automática
está pausada (`Espaço`). `Seta esquerda`/`Seta direita` navegam manualmente.

---

## Ao adicionar um widget novo

Checklist visual (a parte funcional — collector, `registerWidget` — está no
`README.md`):

1. Escolha um accent chapado que ainda não está em uso (ver tabela acima).
2. Desenhe um ícone de 24×24 seguindo o padrão descrito em "Ícones".
3. Não crie CSS novo por widget — os widgets existentes não têm regras CSS
   próprias, só usam as classes genéricas (`.widget`, `.bigvalue`, `.bar`,
   `.widget__footer` etc.) e a var `--accent`. Se o widget precisar de um
   layout muito diferente (como o `.usage` do Claude, que tem duas linhas),
   crie uma classe específica só pro corpo interno, do jeito que
   `claude-usage.js`/`styles.css` fazem com `.usage`/`.usage__row` — nunca
   sobrescreva `.widget` em si.
4. Rode o app (`npm start`) e confira o card ao lado dos outros — se ele
   "gritar" mais que os demais (cor neon, ícone sem contorno, fonte
   diferente), ajuste antes de considerar pronto.

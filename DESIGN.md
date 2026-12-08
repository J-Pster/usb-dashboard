# DESIGN.md

Visual system for USB Dashboard v2.0 (native GTK 4, Cairo, and Libadwaita).

The HUD borrows the window language of classic Macintosh System 6/7 (colored titlebars, horizontal pinstripes, 3px ink frames, 4px hard drop shadows, stippled desktop ground) without locking itself to 1-bit monochrome. Every dimension is calibrated for a physical 70mm x 50mm (960x640 logical at 2x scale) secondary monitor viewed from 50 to 70 cm away.

Styles live in `usb_dashboard/ui/style.css` (HUD), `usb_dashboard/ui/settings_style.css` (Settings), `usb_dashboard/ui/hud_window.py` (`build_scaled_css`), and `usb_dashboard/ui/widgets.py` (Cairo meters and pinstripes).

## Core rules

1. **Hard shadows only.** Every card elevation uses a solid offset (`4px 4px 0px 0px #1c1a17` in day mode, `#090806` in night mode) with zero blur and zero glassmorphism.
2. **One flat accent per widget.** Each metric owns its titlebar, icon fill, and VU-meter color so you can tell cards apart from across the desk without reading the title.
3. **Alerts recolor the titlebar and meter, never the whole card.** Warning switches to amber (`#e8a33d` with dark `#1c1a17` ink for 9.8:1 contrast), and critical switches to red (`#d64545`) with a brief two-beat entry pulse on transition.
4. **Concentric corner radii.** Cards use `12px`, inner stat boxes and list rows use `8px`, progress bars and status pills use `6px`.
5. **Physical legibility floor.** At 70mm x 50mm, 1 logical pixel is roughly 0.073 mm. Nothing on the HUD drops below `14px` to `15px` at `scale=1.0`, and hero values sit at `52px` to `60px` (`~4.4 mm` physical height).

## Palette

| Token | Day | Night | Role |
| --- | --- | --- | --- |
| Ground | `#f6efdd` | `#161511` | Window canvas with subtle 8px stipple dot pattern |
| Paper | `#fffaf0` | `#211f19` | Card body, topbar, and primary surfaces |
| Ink | `#1c1a17` | `#f0e8d5` | Primary text, 3px frames, icon outlines |
| Ink soft | `#4b4640` | `#d6ceb8` | Card footers and reset countdowns |
| Ink muted | `#6b645a` | `#afa694` | Secondary labels and dates (AA+ contrast on both themes) |
| Shadow | `#1c1a17` | `#090806` | Solid 4px hard drop shadow |
| Warn | `#e8a33d` | `#e8a33d` | Warning state (uses `#1c1a17` text) |
| Critical | `#d64545` | `#d64545` | Critical state and live heartbeat LED |

### Widget accents

| Widget | Hex | Titlebar ink |
| --- | --- | --- |
| CPU | `#e8a33d` | `#1c1a17` |
| RAM | `#2f74ad` | `#fffaf0` |
| GPU | `#e8593f` | `#fffaf0` |
| Temperature | `#c45a8a` | `#fffaf0` |
| Claude | `#6f5b9e` | `#fffaf0` |
| Antigravity | `#2b7cd3` | `#fffaf0` |
| Dual AI | `#4665b8` | `#fffaf0` |
| Linear | `#2f9e8f` | `#fffaf0` |
| WakaTime | `#3f7f5f` | `#fffaf0` |
| Sentry | `#8a4a9e` | `#fffaf0` |

## Typography

Bundled **Space Grotesk** (SIL OFL 1.1, weights 400, 500, and 700 in `assets/fonts/`) with tabular numerals (`font-feature-settings: "tnum" 1`) so changing digits never shift adjacent bars or units horizontally.

## Motion and Cairo instrumentation

- **Animated numeric roll (`AnimatedValue`)** runs a 220ms `ease_out_cubic` interruptible interpolation for CPU, RAM, GPU, temperatures, and AI usage percentages.
- **Segmented VU-meter (`SegmentedBar`)** draws discrete LED cells with recessed empty slots, a 1.5px flat top bevel, smooth fill easing, and a 1.35s peak-hold decay tick on CPU, RAM, and GPU.
- **Thermal gauge (`ThermalGaugeBar`)** renders a 10-cell flat thermal bar (25C to 100C) inside each temperature tile.
- **Topbar heartbeat (`TopbarHeartbeat`)** triggers a single data-driven pulse only when fresh hardware telemetry arrives.
- **Page rotation (`PageIndicatorBar` and `Gtk.Stack`)** expands the active pill to show live dwell progress, paired with a 260ms `SLIDE_LEFT_RIGHT` transition across the ordered page sequence.

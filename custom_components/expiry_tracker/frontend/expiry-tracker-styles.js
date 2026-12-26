// Inherit Home Assistant theme colors and use container width for sidebar layouts.
export const styles = /* css */ `
  :host {
    display:block; height:100%; min-height:0;
    --paper:var(--card-background-color,#fff);
    --ink:var(--primary-text-color,#182b36);
    --sub:var(--secondary-text-color,#506474);
    --base:var(--primary-background-color,#f3f6f7);
    --line:color-mix(in srgb,var(--ink) 15%,transparent);
    --soft:color-mix(in srgb,var(--ink) 5%,var(--paper));
    --accent:#006b64;
    --tint:color-mix(in srgb,#00a69b 11%,var(--paper));
    --link:color-mix(in srgb,#00a69b 47%,var(--ink));
    --red:color-mix(in srgb,#f2394d 60%,var(--ink));
    --amber:color-mix(in srgb,#e28a08 55%,var(--ink));
    --radius:16px;
    color:var(--ink); background:var(--base);
    font:400 1rem/1.45 var(--paper-font-body1_-_font-family,Roboto,Arial,sans-serif);
    overflow-wrap:anywhere; -webkit-text-size-adjust:100%;
  }
  * { box-sizing:border-box; }
  [hidden] {display:none!important}
  .scroll {overflow:auto; height:100%; overscroll-behavior:contain; container-type:inline-size}
  main {max-width:1160px; margin:auto; padding:0 28px calc(58px + env(safe-area-inset-bottom))}
  header,.brand,.page-top,.actions,.quick-actions,.identity,.copy-id,.toolbar,.inline-options,
  .pagination,#list-meta,.delivery-body,.item-title,.presets,#undo,#notice,#pending {
    display:flex; align-items:center; gap:10px; min-width:0;
  }
  header,.page-top,#list-meta,.delivery-body,.copy-id {justify-content:space-between}
  header {padding:22px 0 18px}
  .brand {gap:6px}
  ha-menu-button {display:inline-flex; margin-left:-6px}
  ha-icon {--mdc-icon-size:20px; flex:none; display:inline-flex; align-items:center; justify-content:center}
  h1,h2,h3,h4,p {margin:0; color:inherit}
  h1 {font-size:clamp(1.25rem,3.8cqw,1.9rem); font-weight:650; letter-spacing:-.035em; line-height:1.15}
  h2 {font-size:1.34rem; line-height:1.25; letter-spacing:-.015em}
  h3 {display:flex; align-items:center; gap:9px; font-size:1.08rem; margin-bottom:16px}
  h3 ha-icon {color:var(--link)}
  h4 {font-size:1rem; margin:15px 0 6px}
  li {margin:4px 0}
  ul {padding-inline-start:20px; margin:8px 0 12px}
  a {color:var(--link); display:inline-flex; align-items:center; gap:6px; min-height:44px; font-weight:500; text-underline-offset:3px}
  a ha-icon {--mdc-icon-size:16px}
  button,input,select,textarea {font:inherit; color:inherit; min-width:0; max-width:100%; background:var(--paper)}
  button,.modes button {
    display:inline-flex; align-items:center; justify-content:center; gap:7px; cursor:pointer; padding:8px 14px;
    border-radius:11px; border:1px solid transparent; font-size:.92rem; font-weight:550; min-height:44px;
    line-height:1.35; text-align:center; overflow-wrap:anywhere;
  }
  button:disabled,input:disabled,select:disabled {opacity:.55;cursor:default}
  button:not(:disabled):hover {background:var(--soft);border-color:var(--line)}
  :focus-visible {outline:3px solid var(--link);outline-offset:3px}
  button.primary {background:var(--accent); color:#fff}
  button.primary:not(:disabled):hover {background:#005750}
  button.secondary {border-color:var(--line)}
  button.quiet {color:var(--link); background:transparent;padding-inline:10px}
  button.on,button[aria-pressed=true],.modes button[aria-pressed=true] {background:var(--tint); color:var(--link);border-color:color-mix(in srgb,#00867e 35%,transparent)}
  button.danger {color:var(--red)}
  button.destructive,button.destructive:not(:disabled):hover {background:#ac2638;color:#fff}
  #screen[aria-busy=true] button {cursor:progress}
  .actions,.quick-actions,.inline-options,.presets,#list-meta,#notice,#undo,#pending,.page-top,.delivery-body {flex-wrap:wrap}
  .actions {gap:7px}
  .summary {display:grid; grid-template-columns: minmax(150px,1.15fr) minmax(102px,.7fr) repeat(2,minmax(0,1.65fr)); gap:10px}
  .summary button {
    display:flex; align-items:flex-start; flex-direction:column; text-align:start; gap:3px;
    min-height:112px; padding:16px 18px; border:1px solid var(--line);border-radius:var(--radius);
    box-shadow:0 1px 2px #00000005;
  }
  .summary .dates {display:none}
  .summary button:disabled {opacity:1}
  .summary .metric:first-child {background:var(--accent);color:white; border-color:var(--accent)}
  .metric strong {font-weight:550;line-height:1.15; font-size:2rem;font-variant-numeric:tabular-nums}
  .summary-item span,.meta,.hint,.item-date,.history time,#results-count {color:var(--sub); font-size:.88rem; font-weight:400}
  .summary-item .eyebrow {color:var(--link); display:flex; gap:6px; font-weight:550; align-items:center}
  .eyebrow ha-icon {--mdc-icon-size:17px}
  .summary-item strong {font-size:1.04rem; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; width:100%}
  .delivery,.preview,.editor-banner,#undo,#pending,#notice,.inline-error {
    border:1px solid var(--line); border-radius:12px; margin-block:12px; background:var(--paper);
    padding:11px 16px; font-size:.91rem;
  }
  #delivery:empty {height:12px}
  .delivery {padding:0 16px; margin-bottom:16px; color:var(--link)}
  summary {cursor:pointer; min-height:46px;list-style:none;display:flex;align-items:center;gap:9px}
  summary::-webkit-details-marker {display:none}
  summary ha-icon:last-child {margin-inline-start:auto}
  details[open] summary ha-icon:last-child {transform:rotate(180deg)}
  .delivery-body {padding:0 0 9px;gap:4px 12px; color:var(--ink)}
  .delivery-body > span {flex:1 1 270px}
  .delivery-body .actions {gap:4px 12px}
  .caution,.editor-banner {background:color-mix(in srgb,#ec9c19 10%,var(--paper));border-color:color-mix(in srgb,#ec9c19 45%,transparent);color:var(--ink)}
  .caution summary ha-icon:first-child {color:var(--amber)}
  #notice,.inline-error {background:color-mix(in srgb,#d42b3d 8%,var(--paper));border-color:var(--red)}
  #undo,#pending {background:var(--tint);gap:8px; padding-block:6px}
  #notice span,#pending span,#undo span {flex:1 1 160px}
  #toasts:not(:empty) {
    position:fixed; z-index:6; bottom:calc(18px + env(safe-area-inset-bottom)); inset-inline-end:18px;
    padding:13px 18px; max-width:min(420px,calc(100vw - 36px)); border-radius:12px; color:#fff;
    background:#152e32; box-shadow:0 6px 24px #0002; pointer-events:none; font-size:.93rem;
  }
  label {display:flex; flex-direction:column; gap:6px; color:var(--ink); font-size:.94rem; font-weight:500; min-width:0}
  input:not([type=checkbox]),select,textarea {
    display:block; background:var(--paper); width:100%; min-height:46px; border:1px solid color-mix(in srgb,var(--ink) 27%,transparent);
    border-radius:10px; padding:10px 12px; font-size:1rem; font-weight:400; line-height:1.4;
  }
  input::placeholder,textarea::placeholder {color:var(--sub);opacity:1}
  input[type=date] {appearance:none; min-width:0}
  input[aria-invalid=true],textarea[aria-invalid=true] {border-color:var(--red)}
  input[type=checkbox] {width:20px;height:20px;accent-color:var(--accent);cursor:pointer;margin:0;flex:none}
  textarea {resize:vertical; min-height:84px}
  .tick,.selection {min-height:44px; cursor:pointer; flex-direction:row;align-items:center;gap:9px}
  .tick {font-weight:400}
  .toolbar {gap:8px}
  .search {position:relative; flex:1}
  .search ha-icon {position:absolute;inset-inline-start:13px;top:50%;transform:translateY(-50%);color:var(--sub)}
  .search input[type=search] {padding-inline-start:42px;text-overflow:ellipsis}
  .filters {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px 14px; align-items:end; margin-top:12px}
  .modes {display:flex;gap:5px; margin-top:12px}
  .modes button {background:transparent}
  #list-meta {min-height:46px; gap:2px 6px}
  #results-count {white-space:normal}
  #results[aria-busy=true] {opacity:.5}
  .group {margin:0 0 18px}
  .group h2 {font-size:1.12rem}
  .group-title {background:transparent; padding-inline:0 8px; font-size:1.05rem;text-align:start}
  .count,.badge {display:inline-flex;align-items:center;justify-content:center; border-radius:30px;font-weight:550;line-height:1.25;text-align:center}
  .count {min-width:24px;padding:4px 7px;background:var(--soft);font-size:.84rem}
  .badge {background:var(--soft); color:var(--sub);font-size:.8rem;padding:5px 10px}
  .badge.valid,.badge.actionable {color:var(--link);background:var(--tint)}
  .badge.urgent,.badge.expired {color:var(--red);background:color-mix(in srgb,#e13b51 10%,var(--paper))}
  .badge.warning {color:var(--amber);background:color-mix(in srgb,#e39319 13%,var(--paper))}
  .item-card {
    display:grid;grid-template-columns:44px minmax(0,1fr) minmax(120px,auto) auto;
    grid-template-areas:"icon body date quick"; align-items:center;gap:9px 16px;
    background:var(--paper); border:1px solid var(--line); border-radius:var(--radius);
    padding:14px 18px; margin:8px 0;
  }
  .item-card.with-select {grid-template-columns:44px 44px minmax(0,1fr) minmax(120px,auto) auto;grid-template-areas:"pick icon body date quick";padding-inline-start:2px;column-gap:12px}
  .item-card.selected {background:var(--tint);border-color:var(--link)}
  .item-card .selection {grid-area:pick;justify-content:center;min-width:44px}
  .category-icon {grid-area:icon;width:44px;height:44px;flex-shrink:0;display:grid;place-items:center;background:var(--soft);color:var(--link);border-radius:13px}
  .category-icon ha-icon {--mdc-icon-size:24px}
  .item-content {grid-area:body;min-width:0}
  .item-title {gap:5px}
  .item-title .title-button {max-width:100%}
  .item-title span {color:var(--amber)}
  .item-title ha-icon {--mdc-icon-size:16px}
  .title-button {background:transparent;padding:4px 0;justify-content:flex-start;text-align:start;font-size:1.03rem;font-weight:600;line-height:1.3}
  .title-button:hover,.group-title:hover {text-decoration:underline;text-underline-offset:3px}
  .item-date {grid-area:date;display:flex;align-items:flex-end;flex-direction:column;gap:6px;max-width:230px;text-align:end}
  .quick-actions {grid-area:quick; justify-content:flex-end;max-width:320px;gap:5px}
  .quick-actions button {max-width:100%;padding-inline:10px}
  .timeline-row {border-radius:6px 14px 14px 6px; border-inline-start:4px solid var(--link)}
  .pagination {justify-content:center;margin:20px 0;flex-wrap:wrap}
  .pagination span {font-size:.9rem}
  .editor,.detail {max-width:810px;margin:auto}
  .page-top {margin-bottom:14px}
  .surface {padding:24px; border:1px solid var(--line);border-radius:var(--radius);background:var(--paper);margin:12px 0}
  .surface .hint {margin:6px 0 10px}
  .surface label .hint {margin:0}
  .fields {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}
  .fields .wide {grid-column:1/-1}
  .inline-options {gap:4px 24px}
  .presets {gap:5px;margin:9px 0}
  .presets button {border:1px solid var(--line);font-size:.85rem}
  .warning-dates {display:grid;gap:4px}
  .preview {white-space:pre-line;background:var(--tint);border:none;margin-bottom:0}
  .preview.caution {background:color-mix(in srgb,#ec9c19 15%,var(--paper))}
  .form-actions {position:sticky;bottom:0;padding:10px 14px calc(10px + env(safe-area-inset-bottom));background:var(--paper);border:1px solid var(--line);border-radius:14px;z-index:2;box-shadow:0 -4px 15px #00000008}
  .form-actions .actions {justify-content:end}
  .form-actions .inline-error {margin:0 0 8px}
  .editor input,.editor select,.editor textarea {scroll-margin-block:50px 180px}
  .identity {gap:14px}
  .identity h2 {margin:8px 0 3px}
  dl {display:grid;grid-template-columns:minmax(105px,1fr) minmax(0,2fr);gap:10px 14px}
  dt {font-size:.93rem; color:var(--sub)}
  dd {margin:0;white-space:pre-wrap}
  .copy-id {padding-top:10px; border-top:1px solid var(--line);flex-wrap:wrap}
  code {font-size:.85rem}
  .history {list-style:none; padding:0;margin:0}
  .history li {display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;padding-top:8px}
  .history li+li {border-top:1px solid var(--line)}
  .empty {text-align:center; padding:36px 20px}
  .empty>ha-icon {--mdc-icon-size:40px;color:var(--link);margin-bottom:16px}
  .empty p {max-width:480px; margin:12px auto; color:var(--sub)}
  dialog {width:min(490px,calc(100vw - 24px));max-width:100%;max-height:calc(100dvh - 40px);padding:24px;background:var(--paper);color:var(--ink);border:1px solid var(--line);border-radius:20px;box-shadow:0 24px 80px #0003}
  dialog::backdrop {background:rgba(9,24,31,.46)}
  dialog form {display:grid;grid-template-columns:minmax(0,1fr);gap:16px}
  dialog .preview,dialog .inline-error {margin:0}
  dialog .actions {justify-content:flex-end}
  .affected {max-height:35dvh;overflow:auto;margin:0}
  @container (max-width:990px) {
    .item-card {grid-template-columns:44px minmax(0,1fr) minmax(120px,auto);grid-template-areas:"icon body date" ". quick quick"}
    .item-card.with-select {grid-template-columns:44px 44px minmax(0,1fr) minmax(120px,auto);grid-template-areas:"pick icon body date" ". . quick quick"}
    .quick-actions {max-width:none;justify-content:flex-start}
  }
  @container (max-width:760px) {
    main {padding-inline:14px}
    header {padding:12px 0}
    .summary {grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
    .summary button {padding:10px 14px;min-height:0}
    .summary .metric {flex-direction:row;align-items:center;justify-content:space-between}
    .metric strong {font-size:1.32rem}
    .filters {grid-template-columns:repeat(2,minmax(0,1fr))}
    .summary-item .eyebrow {font-size:.85rem}
    .item-date {max-width:175px}
    .surface {padding:18px}
  }
  @container (max-width:590px) {
    main {padding-inline:10px}
    .summary .dates {display:flex;flex-direction:row;align-items:center;justify-content:center;grid-column:1/-1;min-height:44px;padding:4px 8px}
    .dates[aria-expanded="false"] ~ .summary-item {display:none}
    .summary-item {grid-column:1/-1}
    .summary .metric {padding:9px 10px;font-size:.88rem;min-height:52px}
    .delivery {padding-inline:10px;margin-block:8px;font-size:.86rem}
    .delivery-body {gap:2px}
    .delivery-body > span {flex-basis:100%}
    .modes {margin-top:8px;gap:3px}
    .modes button {flex:1;padding-inline:4px;gap:4px;font-size:.86rem}
    #list-meta {min-height:42px}
    .toolbar button {padding-inline:10px}
    .group-title {font-size:1rem}
    .item-card,.item-card.with-select {
      padding:10px;gap:7px 10px;grid-template-columns:44px minmax(0,1fr);
      grid-template-areas:"icon body" "date date" "quick quick";
    }
    .item-card.with-select {padding-inline-start:2px;gap:6px;grid-template-columns:44px 40px minmax(0,1fr);grid-template-areas:"pick icon body" "date date date" "quick quick quick"}
    .item-card .category-icon {width:38px;height:38px}
    .item-date {max-width:none;align-items:center;flex-direction:row;flex-wrap:wrap;gap:5px 10px;margin-inline-start:8px;text-align:start}
    .quick-actions {margin-inline-start:8px}
    .quick-actions button {font-size:.87rem}
    .item-title {gap:1px}
    .title-button {font-size:1rem}
    .meta,.item-date {font-size:.83rem}
    .fields {grid-template-columns:minmax(0,1fr)}
    .surface {padding:15px}
    .page-top .actions {gap:4px}
    .editor,.detail {padding-bottom:0}
    .form-actions {padding-inline:8px}
    dialog {padding:18px}
  }
  @container (max-width:390px) {
    .modes ha-icon,.toolbar button ha-icon,.quick-actions button ha-icon {display:none}
    .filters {grid-template-columns:1fr}
    .item-card.with-select {grid-template-columns:44px minmax(0,1fr);grid-template-areas:"pick body" "date date" "quick quick"}
    .item-card.with-select .category-icon {display:none}
    .brand {gap:0}
    header button {padding-inline:9px}
    dl {grid-template-columns:1fr;gap:4px}
    dd+dt {margin-top:8px}
  }
`;

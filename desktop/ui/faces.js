// Portraits for the team. face(look, mood) returns an SVG string.
// mood: "idle" (blinks), "working" (looks around at a laptop), "happy" (just finished),
// "worried" (something went wrong). The look comes from qoreteam/personas.toml.
//
// Everyone dresses for the office (outfit: suit, suit_open, blazer, dress), except the odd
// genius (outfit: tee, hair: wild).
let faceCount = 0;

function face(look = {}, mood = "idle") {
  const id = "f" + (++faceCount);
  const shade = (hex, f) => { const n = parseInt(String(hex).slice(1), 16) || 0; const c = (v) => Math.max(0, Math.min(255, Math.round(v * f)));
    return "#" + [n >> 16, (n >> 8) & 255, n & 255].map(v => c(v).toString(16).padStart(2, "0")).join(""); };
  const light = (hex) => { const n = parseInt(String(hex).slice(1), 16) || 0; return ((n >> 16) + ((n >> 8) & 255) + (n & 255)) / 3 > 150; };
  const skin = look.skin || "#f2c6a0", hc = look.hair_color || "#4a2f1d", bg = look.bg || "#c8b48a", ink = "#24201c";
  const ex = new Set(look.extras || []);
  const hair = look.hair || "short";
  const outfit = look.outfit || "suit";
  const jacket = look.suit || look.shirt || "#2b2f3a";
  const inner = look.inner || "#f2efe8";
  const tie = look.tie || "#6e2a35";
  const browC = light(hc) ? shade(hc, .62) : shade(hc, .85);

  // ---- hair behind the head --------------------------------------------------------------
  let back = "";
  if (hair === "long") back = `<path d="M22.5 46 Q21 17 50 17 Q79 17 77.5 46 L80 86 Q50 92 20 86 Z" fill="${hc}"/>`;
  if (hair === "wavy") back = `<path d="M22 48 Q19 18 50 17.5 Q81 18 78 48 Q83 62 79 76 Q74 82 70 74 L30 74 Q26 82 21 76 Q17 62 22 48Z" fill="${hc}"/>`;
  if (hair === "bob") back = `<path d="M21.5 46 Q20 17 50 17 Q80 17 78.5 46 L80.5 68 Q75 72.5 69.5 68.5 L30.5 68.5 Q25 72.5 19.5 68 Z" fill="${hc}"/>`;
  if (hair === "ponytail") back = `<path d="M70 52 Q83 58 80 82 Q76 88 72 82 Q75 64 66 56Z" fill="${hc}"/>`;
  if (hair === "bun") back = `<circle cx="50" cy="17" r="9" fill="${hc}"/><path d="M42 18 Q50 22 58 18" stroke="${shade(hc, .75)}" stroke-width="1" fill="none"/>`;
  if (hair === "twinbuns") back = `<circle cx="27" cy="23" r="9.5" fill="${hc}"/><circle cx="73" cy="23" r="9.5" fill="${hc}"/>`;
  if (hair === "wild") {
    // the odd genius: a big, uncombed frizz going every way, never brushed
    let d = "", tex = "";
    const n = 30, noise = [3, -2, 5, 0, -3, 6, 1, -1, 7, -2, 4, 0, 8, -3, 2, 6, -1, 9, 1, -2, 6, 3, -3, 7, 0, 4, -2, 5, 2, -1, 4];
    for (let i = 0; i <= n; i++) {
      const t = Math.PI * (0.93 + 1.14 * i / n), r = 31 + noise[i] * 1.1;
      const x = 50 + Math.cos(t) * r * 1.06, y = 40 + Math.sin(t) * r * .98;
      if (i === 0) d = `M${x.toFixed(1)} ${y.toFixed(1)}`;
      else { const rr = 4.2 + (i % 3) * 1.1; d += ` A${rr} ${rr} 0 0 1 ${x.toFixed(1)} ${y.toFixed(1)}`; }
      if (i % 2 && i < n) tex += `<path d="M${(50 + Math.cos(t) * (r - 6)).toFixed(1)} ${(40 + Math.sin(t) * (r - 6)).toFixed(1)} q${(Math.cos(t + 1) * 5).toFixed(1)} ${(Math.sin(t + 1) * 5).toFixed(1)} ${(Math.cos(t) * 7).toFixed(1)} ${(Math.sin(t) * 7).toFixed(1)}"/>`;
    }
    back = `<path d="${d} Q50 58 ${(50 + Math.cos(Math.PI * .93) * 31 * 1.06).toFixed(1)} ${(40 + Math.sin(Math.PI * .93) * 31 * .98).toFixed(1)}Z" fill="${hc}"/>
      <g stroke="${shade(hc, .7)}" stroke-width="1.15" fill="none" stroke-linecap="round">${tex}
        <path d="M13 35 Q6 30 9 22"/><path d="M88 31 Q95 26 92 18"/><path d="M47 5 Q52 -1 58 3"/><path d="M27 12 Q21 7 23 1"/><path d="M73 10 Q79 5 83 9"/><path d="M10 50 Q4 52 6 58"/><path d="M91 48 Q97 51 94 57"/></g>
      <g stroke="${shade(hc, 1.12)}" stroke-width=".9" fill="none" stroke-linecap="round" opacity=".8"><path d="M35 14 q4 -3 7 1"/><path d="M58 12 q4 -2 6 2"/><path d="M20 27 q-2 4 1 7"/><path d="M80 25 q3 3 0 7"/></g>`;
  }

  // ---- hair on top of the head -----------------------------------------------------------
  const cap = `<path d="M24.5 45 Q24 19 50 19 Q76 19 75.5 45 Q68 31 50 30.5 Q32 31 24.5 45Z" fill="${hc}"/>`;
  let front = "";
  if (["short", "long", "wavy", "twinbuns"].includes(hair)) front = cap;
  if (hair === "wavy" || hair === "long") front += `<path d="M24.5 45 Q30 30 44 29 Q36 36 34 47Z" fill="${hc}"/>`;
  if (hair === "side_part") front = `<path d="M24.5 46 Q23 18.5 50 18 Q77 18.5 75.5 46 Q74.5 35 68 31.5 Q58 28 44 30 Q31 33 24.5 46Z" fill="${hc}"/>
      <path d="M40 30.5 Q52 23.5 70 30 Q57 27.5 45 33.5Z" fill="${shade(hc, 1.18)}" opacity=".55"/>
      <path d="M39 21.5 Q38 26 39.5 30.5" stroke="${shade(hc, .7)}" stroke-width="1.1" fill="none" stroke-linecap="round"/>`;
  if (hair === "slick") front = `<path d="M25 44 Q24 18 50 17.5 Q76 18 75 44 Q73 29 50 27.5 Q27 29 25 44Z" fill="${hc}"/>
      <g stroke="${shade(hc, 1.35)}" stroke-width=".8" fill="none" opacity=".55" stroke-linecap="round"><path d="M33 26 Q45 20 62 22"/><path d="M30 31 Q45 24 68 26.5"/><path d="M38 21.5 Q50 18.5 62 20"/></g>`;
  if (hair === "bob") front = `<path d="M23.5 46 Q22.5 18 50 18 Q77.5 18 76.5 46 Q73 32 60 29 Q46 27 36 33 Q28 38 23.5 46Z" fill="${hc}"/>
      <path d="M36 33 Q49 25.5 66 30 Q52 30 40 38Z" fill="${shade(hc, .85)}"/>`;
  if (hair === "bun" || hair === "ponytail") front = `<path d="M24.5 45 Q24 19 50 19 Q76 19 75.5 45 Q70 32 50 31 Q30 32 24.5 45Z" fill="${hc}"/>
      <path d="M50 19.5 Q47 25 49 31" stroke="${shade(hc, .72)}" stroke-width="1" fill="none"/>
      <g stroke="${shade(hc, 1.3)}" stroke-width=".7" fill="none" opacity=".5"><path d="M34 27 Q42 22 48 21"/><path d="M66 27 Q58 22 52 21"/></g>`;
  if (hair === "curly") front = [[28, 34], [34, 25], [43, 21], [53, 20], [62, 23], [70, 29], [73, 38], [25, 42]]
    .map(([x, y]) => `<circle cx="${x}" cy="${y}" r="8" fill="${hc}"/>`).join("");
  if (hair === "spiky") front = `<path d="M24.5 44 L27 23 L35 31 L39 14 L47 27 L53 12 L59 27 L67 16 L69 31 L77 24 L75.5 44 Q65 31 50 31 Q35 31 24.5 44Z" fill="${hc}"/>`;
  if (hair === "mohawk") front = `<path d="M43 33 L45 9 L50 15 L55 7 L57 33 Q50 30 43 33Z" fill="${hc}"/>`;
  if (hair === "bald") front = `<path d="M25.5 42 Q26 21 50 20.5 Q74 21 74.5 42 Q66 30 50 29.5 Q34 30 25.5 42Z" fill="${hc}" opacity=".28"/>`;
  if (hair === "wild") front = `<path d="M25 40 Q25 24 37 22 Q43 18.5 50 21.5 Q57 18.5 63 22 Q75 24 75 40 Q71 30.5 64 29.5 Q60 26 55 27.5 Q50 25 45 27.5 Q40 26 36 29.5 Q29 30.5 25 40Z" fill="${hc}"/>
      <g stroke="${shade(hc, .7)}" stroke-width="1.1" fill="none" stroke-linecap="round"><path d="M41 28 q-3 4 -1 8"/><path d="M60 28 q3 3 2 7"/><path d="M50 26 q-2 -4 1 -7"/></g>`;

  // ---- eyes, brows and mouth: composed, professional expressions -----------------------
  let eyes, mouth;
  const dot = (x) => `<ellipse cx="${x}" cy="47" rx="2.3" ry="2.9" fill="${ink}"/><circle cx="${x + .8}" cy="46" r=".75" fill="#fff"/>`;
  let brows = `<path d="M36.5 41.2 Q41 39.3 45.2 40.8 M54.8 40.8 Q59 39.3 63.5 41.2" stroke="${browC}" stroke-width="1.9" fill="none" stroke-linecap="round"/>`;
  if (mood === "happy") {
    eyes = `<path d="M38 47.8 Q41 45 44 47.8 M56 47.8 Q59 45 62 47.8" stroke="${ink}" stroke-width="2" fill="none" stroke-linecap="round"/>`;
    mouth = `<path d="M43 56 Q50 62 57 56" stroke="${shade(skin, .45)}" stroke-width="2.1" fill="none" stroke-linecap="round"/>`;
  } else if (mood === "worried") {
    eyes = `<g>${dot(41)}${dot(59)}</g>`;
    brows = `<path d="M36.8 42 L44.6 39.6 M63.2 42 L55.4 39.6" stroke="${browC}" stroke-width="1.9" stroke-linecap="round"/>`;
    mouth = `<path d="M45 59 Q50 56 55 59" stroke="${shade(skin, .45)}" stroke-width="1.9" fill="none" stroke-linecap="round"/>`;
  } else if (mood === "working") {
    eyes = `<g class="eyes"><g class="blink">${dot(41)}${dot(59)}</g></g>`;
    brows = `<path d="M36.8 41 Q41 40 45.2 40.4 M54.8 40.4 Q59 40 63.2 41" stroke="${browC}" stroke-width="1.9" fill="none" stroke-linecap="round"/>`;
    mouth = `<path class="mouth" d="M46.5 57.6 L53.5 57.6" stroke="${shade(skin, .45)}" stroke-width="1.8" stroke-linecap="round"/>`;
  } else {
    eyes = `<g class="blink">${dot(41)}${dot(59)}</g>`;
    mouth = `<path d="M45 56.6 Q50 59 55 56.6" stroke="${shade(skin, .45)}" stroke-width="1.9" fill="none" stroke-linecap="round"/>`;
  }
  const nose = `<path d="M50.5 47 Q48.3 52.4 50.8 53.2" stroke="${shade(skin, .72)}" stroke-width="1.3" fill="none" stroke-linecap="round"/>`;

  // ---- face details and accessories -----------------------------------------------------
  let over = "", under = "";
  if (ex.has("stubble")) under += `<path d="M27.5 51 Q29.5 73 50 73 Q70.5 73 72.5 51 Q67 63.5 50 64 Q33 63.5 27.5 51Z" fill="#6f6a63" opacity=".26"/>
      <path d="M42 61.5 Q50 59 58 61.5 Q50 63.5 42 61.5Z" fill="#6f6a63" opacity=".3"/>`;
  if (ex.has("beard")) under += `<path d="M27.5 50 Q29 73.5 50 74 Q71 73.5 72.5 50 Q67 62 58.5 62 Q50 60 41.5 62 Q33 62 27.5 50Z" fill="${hc}"/>`;
  if (ex.has("bags")) under += `<path d="M37.5 51.3 Q41 53.2 44.5 51.3 M55.5 51.3 Q59 53.2 62.5 51.3" stroke="${shade(skin, .74)}" stroke-width="1" fill="none" stroke-linecap="round"/>`;
  if (ex.has("freckles")) under += [[35, 53], [38, 55], [34, 56], [65, 53], [62, 55], [66, 56]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r=".8" fill="#b9714a"/>`).join("");
  if (ex.has("glasses")) over += `<g stroke="#1d1a17" stroke-width="1.4" fill="rgba(255,255,255,.12)"><rect x="34.2" y="42.4" width="13.2" height="9" rx="2.2"/><rect x="52.6" y="42.4" width="13.2" height="9" rx="2.2"/><path d="M47.4 45.6 Q50 44.4 52.6 45.6 M34.2 45 L26 44 M65.8 45 L74 44" fill="none"/></g>`;
  if (ex.has("roundglasses")) over += `<g stroke="#8a7a5a" stroke-width="1.3" fill="rgba(255,255,255,.12)"><circle cx="41" cy="47" r="6.2"/><circle cx="59" cy="47" r="6.2"/><path d="M47.2 46 Q50 44.6 52.8 46" fill="none"/></g>`;
  if (ex.has("goggles")) over += `<path d="M24 33 Q50 27 76 33" stroke="#555" stroke-width="3" fill="none"/><circle cx="41" cy="31" r="6" fill="#9fd8f5" stroke="#555" stroke-width="2"/><circle cx="59" cy="31" r="6" fill="#9fd8f5" stroke="#555" stroke-width="2"/>`;
  if (ex.has("cap")) over += `<path d="M24 37 Q25 15 50 15 Q75 15 76 37Z" fill="${shade(jacket, .8)}"/><path d="M50 34 L88 33 Q89 38.5 78 39 L50 38Z" fill="${shade(jacket, .65)}"/>`;
  if (ex.has("beanie")) over += `<path d="M24 38 Q24 12 50 12 Q76 12 76 38Z" fill="${shade(jacket, .85)}"/><rect x="22.5" y="33" width="55" height="8" rx="4" fill="${shade(jacket, .65)}"/>`;
  if (ex.has("beret")) over += `<ellipse cx="46" cy="22" rx="25" ry="9" fill="${shade(jacket, .8)}" transform="rotate(-10 46 22)"/>`;
  if (ex.has("headphones")) over += `<path d="M23 47 Q22 12 50 12 Q78 12 77 47" stroke="#3b3b4f" stroke-width="4" fill="none"/><rect x="17" y="40" width="9" height="15" rx="4" fill="#3b3b4f"/><rect x="74" y="40" width="9" height="15" rx="4" fill="#3b3b4f"/>`;
  if (ex.has("earring") || ex.has("studs")) under += `<circle cx="24.6" cy="54.5" r="1.5" fill="#e6c77a"/><circle cx="75.4" cy="54.5" r="1.5" fill="#e6c77a"/>`;

  // ---- what they wear ----------------------------------------------------------------------
  const shoulders = `M11 104 Q13 78 37.5 73.6 L50 74.2 L62.5 73.6 Q87 78 89 104Z`;
  let body = "";
  const lapels = (narrow) => {
    const w = narrow ? 2.5 : 0;
    return `<path d="M38.3 73.4 L50 100 L${44.5 + w} 88.5 L${35.5 + w} 83 L${40.5 + w} 79.5Z" fill="${shade(jacket, .78)}"/>
      <path d="M61.7 73.4 L50 100 L${55.5 - w} 88.5 L${64.5 - w} 83 L${59.5 - w} 79.5Z" fill="${shade(jacket, .78)}"/>
      <path d="M38.3 73.4 L50 100 L61.7 73.4" stroke="${shade(jacket, .55)}" stroke-width=".6" fill="none"/>`;
  };
  if (outfit === "suit" || outfit === "suit_open") {
    body = `<path d="${shoulders}" fill="${jacket}"/>
      <path d="M39 73.4 L50 100 L61 73.4 Q50 77.5 39 73.4Z" fill="${inner}"/>
      <path d="M40.2 72.6 L46.6 82.5 L50 76.4Z" fill="${shade(inner, .93)}" stroke="${shade(inner, .78)}" stroke-width=".5"/>
      <path d="M59.8 72.6 L53.4 82.5 L50 76.4Z" fill="${shade(inner, .93)}" stroke="${shade(inner, .78)}" stroke-width=".5"/>`;
    if (outfit === "suit") body += `<path d="M47.7 76.6 L52.3 76.6 L51.5 80.4 L48.5 80.4Z" fill="${shade(tie, .85)}"/>
      <path d="M48.5 80.4 L51.5 80.4 L53.6 96.5 L50 100.5 L46.4 96.5Z" fill="${tie}"/>
      <path d="M48.9 84 L52.2 88 M48.2 89 L52.8 93.5" stroke="${shade(tie, 1.35)}" stroke-width=".7" opacity=".5"/>`;
    else body += `<path d="M50 76.4 L50 100" stroke="${shade(inner, .82)}" stroke-width=".6"/>`;
    body += lapels(false);
  } else if (outfit === "blazer") {
    body = `<path d="${shoulders}" fill="${jacket}"/>
      <path d="M38.5 73.4 L50 99 L61.5 73.4 Q50 76 38.5 73.4Z" fill="${inner}"/>
      <path d="M41.5 73.6 Q50 85 58.5 73.6" fill="${shade(skin, .97)}"/>
      <path d="M41.5 73.6 Q50 85 58.5 73.6" stroke="${shade(inner, .8)}" stroke-width=".7" fill="none"/>` + lapels(true);
  } else if (outfit === "dress") {
    body = `<path d="${shoulders}" fill="${jacket}"/>
      <path d="M37 74.2 Q50 80.5 63 74.2 L62.5 73.6 L37.5 73.6Z" fill="${shade(skin, .97)}"/>
      <path d="M37 74.2 Q50 80.5 63 74.2" stroke="${shade(jacket, .7)}" stroke-width="1" fill="none"/>
      <path d="M33 104 L35 86 M67 104 L65 86" stroke="${shade(jacket, .82)}" stroke-width=".8"/>`;
  } else if (outfit === "tee") {
    // the odd genius: the same plain, slightly worn grey tee every day
    body = `<path d="M11 104 Q12 79 36 73.8 Q50 72.5 64 73.8 Q88 79 89 104Z" fill="${jacket}"/>
      <path d="M40.5 73.6 Q50 81 59.5 73.6" stroke="${shade(jacket, .7)}" stroke-width="2.4" fill="none"/>
      <path d="M40.5 73.6 Q50 79 59.5 73.6 L58 73.2 Q50 77.2 42 73.2Z" fill="${shade(skin, .9)}"/>
      <g stroke="${shade(jacket, .78)}" stroke-width=".9" fill="none" stroke-linecap="round">
        <path d="M27 88 Q31 92 30 98"/><path d="M72 86 Q68 91 70 97"/><path d="M44 90 Q48 93 46 99"/><path d="M57 87 Q61 89 60 94"/></g>
      <path d="M56.5 75.5 l1.5 1.4 m-.2 -1.8 l.9 1.6" stroke="${shade(jacket, .6)}" stroke-width=".6"/>
      <circle cx="38" cy="94" r="1.6" fill="${shade(jacket, .85)}"/>`;
  } else {
    body = `<path d="M17 104 Q19 75 50 73 Q81 75 83 104Z" fill="${jacket}"/>`;     // older custom looks
  }
  if (ex.has("tie") && outfit !== "suit") body += `<path d="M50 74 L46.5 78 L48.5 80 L46 94 L50 98 L54 94 L51.5 80 L53.5 78Z" fill="${tie}"/>`;
  if (ex.has("bowtie")) body += `<path d="M50 76.5 L44.5 73.6 L44.5 79.4Z M50 76.5 L55.5 73.6 L55.5 79.4Z" fill="${tie}"/><circle cx="50" cy="76.5" r="1.5" fill="${shade(tie, .7)}"/>`;
  if (ex.has("pearls")) body += [-12, -8, -4, 0, 4, 8, 12].map(dx => { const x = 50 + dx, y = 74.4 + (144 - dx * dx) / 144 * 5.6;
    return `<circle cx="${x}" cy="${y.toFixed(2)}" r="1.25" fill="#f5efe2" stroke="#cbbf9f" stroke-width=".35"/>`; }).join("");
  if (ex.has("pocket_square")) body += `<path d="M64 91.5 L72 90.6" stroke="${shade(jacket, .6)}" stroke-width=".9"/><path d="M65 91.4 L66.4 88.4 L68 90.6 L69.6 88 L71 90.8Z" fill="${shade(inner, .98)}"/>`;
  if (ex.has("lapel_pin")) body += `<circle cx="38" cy="85" r="1.3" fill="#d4af5a"/>`;

  const laptop = mood === "working"
    ? `<g class="laptop"><rect x="28" y="82" width="44" height="22" rx="3" fill="#24221e"/><rect x="31" y="85" width="38" height="16" rx="2" fill="#d9cfb8" class="screen"/><circle cx="50" cy="93" r="1.6" fill="#fff" opacity=".7"/></g>` : "";

  return `<svg class="face ${mood}" viewBox="0 0 100 100" aria-hidden="true">
    <defs><clipPath id="${id}"><circle cx="50" cy="50" r="50"/></clipPath></defs>
    <g clip-path="url(#${id})">
      <rect width="100" height="100" fill="#141310"/>
      <circle cx="50" cy="44" r="46" fill="${bg}" opacity=".14"/>
      <circle cx="50" cy="44" r="30" fill="${bg}" opacity=".08"/>
      <g class="person" transform="translate(4.5 3) scale(.91)">
        ${back}${body}
        <path d="M44 63 L56 63 L56.5 75.5 Q50 78 43.5 75.5Z" fill="${shade(skin, .9)}"/>
        <circle cx="25" cy="48" r="4.6" fill="${shade(skin, .95)}"/><circle cx="75" cy="48" r="4.6" fill="${shade(skin, .95)}"/>
        <ellipse cx="50" cy="46.5" rx="25" ry="26" fill="${skin}"/>
        ${under}
        <ellipse cx="35" cy="54" rx="4" ry="2.3" fill="#e0806f" opacity=".14"/><ellipse cx="65" cy="54" rx="4" ry="2.3" fill="#e0806f" opacity=".14"/>
        ${nose}${eyes}${brows}${mouth}${front}${over}
      </g>
      ${laptop}
    </g>
    <circle cx="50" cy="50" r="49.3" fill="none" stroke="#c8b48a" stroke-opacity=".35" stroke-width="1.2"/>
  </svg>`;
}

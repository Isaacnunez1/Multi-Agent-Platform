// Cartoon faces for the team. face(look, mood) returns an SVG string.
// mood: "idle" (blinks), "working" (looks around at a laptop, bobs), "happy" (just finished),
// "worried" (something went wrong). The look comes from qoreteam/personas.toml.
let faceCount = 0;

function face(look = {}, mood = "idle") {
  const id = "f" + (++faceCount);
  const skin = look.skin || "#f2c6a0", hc = look.hair_color || "#5a3825";
  const shirt = look.shirt || "#8aa4f0", bg = look.bg || "#eef0ff", ink = "#2b2238";
  const ex = new Set(look.extras || []);
  const hair = look.hair || "short";
  const shade = (hex, f) => { const n = parseInt(hex.slice(1), 16); const c = (v) => Math.max(0, Math.min(255, Math.round(v * f)));
    return "#" + [n >> 16, (n >> 8) & 255, n & 255].map(v => c(v).toString(16).padStart(2, "0")).join(""); };

  // Hair behind the head
  let back = "";
  if (hair === "long") back = `<path d="M22 46 Q21 17 50 17 Q79 17 78 46 L81 88 Q50 96 19 88 Z" fill="${hc}"/>`;
  if (hair === "wavy") back = `<path d="M22 50 Q19 19 50 18 Q81 19 78 50 Q82 64 74 70 L26 70 Q18 64 22 50Z" fill="${hc}"/>`;
  if (hair === "ponytail") back = `<ellipse cx="79" cy="50" rx="8" ry="17" fill="${hc}" transform="rotate(-18 79 50)"/>`;
  if (hair === "bun") back = `<circle cx="50" cy="16" r="10" fill="${hc}"/>`;
  if (hair === "twinbuns") back = `<circle cx="27" cy="23" r="9.5" fill="${hc}"/><circle cx="73" cy="23" r="9.5" fill="${hc}"/>`;

  // Hair on top of the head
  const cap = `<path d="M24.5 45 Q24 19 50 19 Q76 19 75.5 45 Q68 31 50 30.5 Q32 31 24.5 45Z" fill="${hc}"/>`;
  let front = "";
  if (["short", "bun", "ponytail", "long", "wavy", "twinbuns"].includes(hair)) front = cap;
  if (hair === "wavy" || hair === "long") front += `<path d="M24.5 45 Q30 30 44 29 Q36 36 34 47Z" fill="${hc}"/>`;
  if (hair === "curly") front = [[28, 34], [34, 25], [43, 21], [53, 20], [62, 23], [70, 29], [73, 38], [25, 42]]
    .map(([x, y]) => `<circle cx="${x}" cy="${y}" r="8" fill="${hc}"/>`).join("");
  if (hair === "spiky") front = `<path d="M24.5 44 L27 23 L35 31 L39 14 L47 27 L53 12 L59 27 L67 16 L69 31 L77 24 L75.5 44 Q65 31 50 31 Q35 31 24.5 44Z" fill="${hc}"/>`;
  if (hair === "mohawk") front = `<path d="M43 33 L45 9 L50 15 L55 7 L57 33 Q50 30 43 33Z" fill="${hc}"/>`;

  // Eyes, brows and mouth by mood
  let eyes, mouth, brows = "";
  const dot = (x) => `<ellipse cx="${x}" cy="47" rx="2.7" ry="3.5" fill="${ink}"/><circle cx="${x + 0.9}" cy="45.6" r="0.9" fill="#fff"/>`;
  if (mood === "happy") {
    eyes = `<path d="M37.5 48 Q41 43.5 44.5 48 M55.5 48 Q59 43.5 62.5 48" stroke="${ink}" stroke-width="2.2" fill="none" stroke-linecap="round"/>`;
    mouth = `<path d="M42 55 Q50 66 58 55 Z" fill="#8b2e3a"/><path d="M45 59.5 Q50 63 55 59.5 Q50 61 45 59.5Z" fill="#ff8a9a"/>`;
  } else if (mood === "worried") {
    eyes = `<g>${dot(41)}${dot(59)}</g>`;
    brows = `<path d="M36.5 42.5 L44 39.8 M63.5 42.5 L56 39.8" stroke="${ink}" stroke-width="1.8" stroke-linecap="round"/>`;
    mouth = `<path d="M44 60 Q50 55.5 56 60" stroke="${ink}" stroke-width="2" fill="none" stroke-linecap="round"/>`;
  } else if (mood === "working") {
    eyes = `<g class="eyes"><g class="blink">${dot(41)}${dot(59)}</g></g>`;
    brows = `<path d="M37 41 Q41 39.5 45 41 M55 41 Q59 39.5 63 41" stroke="${ink}" stroke-width="1.5" fill="none" stroke-linecap="round" opacity=".7"/>`;
    mouth = `<ellipse class="mouth" cx="50" cy="57.5" rx="2.6" ry="2" fill="#8b2e3a"/>`;
  } else {
    eyes = `<g class="blink">${dot(41)}${dot(59)}</g>`;
    mouth = `<path d="M44 56 Q50 61.5 56 56" stroke="${ink}" stroke-width="2" fill="none" stroke-linecap="round"/>`;
  }

  // Accessories
  let over = "", under = "";
  if (ex.has("beard")) under += `<path d="M27 50 Q29 76 50 76 Q71 76 73 50 Q68 64 50 64.5 Q32 64 27 50Z" fill="${hc}"/>`;
  if (ex.has("freckles")) under += [[35, 53], [38, 55], [34, 56], [65, 53], [62, 55], [66, 56]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r=".8" fill="#b9714a"/>`).join("");
  if (ex.has("glasses")) over += `<g stroke="${ink}" stroke-width="1.6" fill="rgba(255,255,255,.18)"><rect x="34.5" y="41.5" width="13" height="10" rx="3"/><rect x="52.5" y="41.5" width="13" height="10" rx="3"/><path d="M47.5 45 L52.5 45" fill="none"/></g>`;
  if (ex.has("roundglasses")) over += `<g stroke="${ink}" stroke-width="1.6" fill="rgba(255,255,255,.18)"><circle cx="41" cy="47" r="6.5"/><circle cx="59" cy="47" r="6.5"/><path d="M47.5 46 Q50 44.5 52.5 46" fill="none"/></g>`;
  if (ex.has("goggles")) over += `<path d="M24 33 Q50 27 76 33" stroke="#555" stroke-width="3" fill="none"/><circle cx="41" cy="31" r="6" fill="#9fd8f5" stroke="#555" stroke-width="2"/><circle cx="59" cy="31" r="6" fill="#9fd8f5" stroke="#555" stroke-width="2"/>`;
  if (ex.has("cap")) over += `<path d="M24 37 Q25 15 50 15 Q75 15 76 37Z" fill="${shade(shirt, .8)}"/><path d="M50 34 L88 33 Q89 38.5 78 39 L50 38Z" fill="${shade(shirt, .65)}"/><circle cx="50" cy="15.5" r="2" fill="${shade(shirt, .65)}"/>`;
  if (ex.has("beanie")) over += `<path d="M24 38 Q24 12 50 12 Q76 12 76 38Z" fill="${shade(shirt, .85)}"/><rect x="22.5" y="33" width="55" height="8" rx="4" fill="${shade(shirt, .65)}"/><circle cx="50" cy="11" r="5" fill="${shade(shirt, 1.25)}"/>`;
  if (ex.has("beret")) over += `<ellipse cx="46" cy="22" rx="25" ry="9" fill="${shade(shirt, .8)}" transform="rotate(-10 46 22)"/><circle cx="46" cy="12.5" r="2.2" fill="${shade(shirt, .6)}"/>`;
  if (ex.has("headphones")) over += `<path d="M23 47 Q22 12 50 12 Q78 12 77 47" stroke="#3b3b4f" stroke-width="4" fill="none"/><rect x="17" y="40" width="9" height="15" rx="4" fill="#3b3b4f"/><rect x="74" y="40" width="9" height="15" rx="4" fill="#3b3b4f"/>`;
  if (ex.has("star")) over += `<path d="M67 18 L69 23 L74.5 23.3 L70.3 26.7 L71.8 32 L67 29 L62.2 32 L63.7 26.7 L59.5 23.3 L65 23Z" fill="#ffd54f" stroke="#e6a700" stroke-width=".8"/>`;
  if (ex.has("pencil")) over += `<g transform="rotate(-35 78 38)"><rect x="74" y="26" width="4.5" height="20" rx="1" fill="#ffca28"/><path d="M74 46 L76.25 51 L78.5 46Z" fill="#f5d6a0"/><rect x="74" y="24" width="4.5" height="3" fill="#ef9a9a"/></g>`;
  if (ex.has("earring")) under += `<circle cx="25" cy="55" r="1.8" fill="#ffd54f"/>`;

  let body = `<path d="M17 104 Q19 75 50 73 Q81 75 83 104Z" fill="${shirt}"/>`;
  if (ex.has("tie")) body += `<path d="M50 74 L46.5 78 L48.5 80 L46 94 L50 98 L54 94 L51.5 80 L53.5 78Z" fill="${shade(shirt, .55)}"/>`;
  if (ex.has("bowtie")) body += `<path d="M50 76 L42 72 L42 80Z M50 76 L58 72 L58 80Z" fill="#e53935"/><circle cx="50" cy="76" r="2" fill="#b71c1c"/>`;

  const laptop = mood === "working"
    ? `<g class="laptop"><rect x="28" y="82" width="44" height="22" rx="3" fill="#2a2721"/><rect x="31" y="85" width="38" height="16" rx="2" fill="#e6d6b3" class="screen"/><circle cx="50" cy="93" r="2" fill="#fff" opacity=".8"/></g>` : "";
  const sparkles = mood === "happy"
    ? `<g class="sparkles" fill="#ffc83d"><path d="M14 22 l2 5 5 2 -5 2 -2 5 -2 -5 -5 -2 5 -2z"/><path d="M84 16 l1.5 3.5 3.5 1.5 -3.5 1.5 -1.5 3.5 -1.5 -3.5 -3.5 -1.5 3.5 -1.5z"/><path d="M86 60 l1.2 3 3 1.2 -3 1.2 -1.2 3 -1.2 -3 -3 -1.2 3 -1.2z"/></g>` : "";

  return `<svg class="face ${mood}" viewBox="0 0 100 100" aria-hidden="true">
    <defs><clipPath id="${id}"><circle cx="50" cy="50" r="50"/></clipPath></defs>
    <g clip-path="url(#${id})">
      <rect width="100" height="100" fill="#141310"/>
      <circle cx="50" cy="44" r="46" fill="${bg}" opacity=".16"/>
      <circle cx="50" cy="44" r="30" fill="${bg}" opacity=".10"/>
      <g class="person">
        ${back}${body}
        <rect x="44" y="64" width="12" height="11" fill="${shade(skin, .92)}"/>
        <circle cx="25" cy="48" r="5" fill="${shade(skin, .95)}"/><circle cx="75" cy="48" r="5" fill="${shade(skin, .95)}"/>
        <circle cx="50" cy="46" r="25.5" fill="${skin}"/>
        ${under}
        <ellipse cx="35" cy="54" rx="4.2" ry="2.6" fill="#ff8a80" opacity=".45"/><ellipse cx="65" cy="54" rx="4.2" ry="2.6" fill="#ff8a80" opacity=".45"/>
        ${eyes}${brows}${mouth}${front}${over}
      </g>
      ${laptop}
    </g>${sparkles}
    <circle cx="50" cy="50" r="49.3" fill="none" stroke="#c8b48a" stroke-opacity=".35" stroke-width="1.2"/>
  </svg>`;
}

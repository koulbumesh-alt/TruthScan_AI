/* =====================================================================
   TRUTHSCAN — MOCK DATA (PROTOTYPE / DEMO DATA)
   No real API, database, or ML model. All results are simulated.
   ===================================================================== */

/* =====================================================================
   TOPIC-AWARE DEFAULT NEWS ARTWORK
   Used only when a publisher supplies no image, or when its image fails
   to load. The artwork is chosen from the article's headline, summary,
   and category so that, for example, a cricket report, an election
   story, a flood alert, and a market update each receive a distinct,
   relevant illustration.
   ===================================================================== */

const NEWS_ICON = {
  election:'<rect x="22" y="54" width="76" height="46" rx="4"/><path d="M22 68h76M46 61h28"/><path d="M38 54V20h44v34"/><path d="m49 36 8 8 15-15"/>',
  government:'<path d="M14 44 60 18l46 26z"/><path d="M22 50h76M20 96h80M12 104h96"/><path d="M32 56v34M50 56v34M70 56v34M88 56v34"/><circle cx="60" cy="34" r="3"/>',
  world:'<circle cx="60" cy="60" r="40"/><ellipse cx="60" cy="60" rx="17" ry="40"/><path d="M20 60h80M27 39h66M27 81h66"/>',
  diplomacy:'<circle cx="60" cy="60" r="40"/><ellipse cx="60" cy="60" rx="17" ry="40"/><path d="M20 60h80M27 39h66M27 81h66"/><path d="M84 18v26M84 18h20l-5 6 5 6H84"/>',
  cricket:'<path d="M74 34v62M86 34v62M98 34v62M71 31h30"/><path d="M24 104 20 100l34-42 8 8z"/><path d="M58 62 68 52"/><circle cx="36" cy="38" r="11"/><path d="M28 31c6 4 11 9 15 15"/>',
  football:'<circle cx="60" cy="60" r="40"/><path d="m60 44 15 11-6 18H51l-6-18z"/><path d="M60 44V20M75 55l22-8M69 73l13 19M51 73 38 92M45 55l-22-8"/>',
  sports:'<path d="M40 20h40v26a20 20 0 0 1-40 0z"/><path d="M40 28H26v6a14 14 0 0 0 14 14M80 28h14v6a14 14 0 0 1-14 14"/><path d="M60 66v14M48 80h24v18H48zM40 102h40"/>',
  ai:'<rect x="34" y="34" width="52" height="52" rx="7"/><path d="M46 16v18M60 16v18M74 16v18M46 86v18M60 86v18M74 86v18M16 46h18M16 60h18M16 74h18M86 46h18M86 60h18M86 74h18"/><path d="M47 73l8-26h2l8 26M50 64h12M72 47v26"/>',
  cyber:'<path d="M60 14 26 27v26c0 25 15 39 34 51 19-12 34-26 34-51V27z"/><rect x="45" y="56" width="30" height="24" rx="3"/><path d="M50 56v-7a10 10 0 0 1 20 0v7M60 64v8"/>',
  technology:'<rect x="22" y="26" width="76" height="50" rx="5"/><path d="M12 88h96l-7 10H19z"/><path d="m50 42-10 9 10 9M70 42l10 9-10 9M64 38l-8 26"/>',
  mobile:'<rect x="38" y="14" width="44" height="92" rx="8"/><path d="M54 22h12"/><circle cx="60" cy="94" r="3"/><path d="M46 34h28v46H46z"/>',
  space:'<path d="M60 14c15 13 19 31 15 52H45c-4-21 0-39 15-52z"/><circle cx="60" cy="40" r="7"/><path d="M45 66 32 82l15-3M75 66l13 16-15-3M52 80l8 20 8-20"/><path d="M14 30h6M17 27v6M100 86h6M103 83v6"/>',
  science:'<circle cx="60" cy="60" r="6"/><ellipse cx="60" cy="60" rx="44" ry="16"/><ellipse cx="60" cy="60" rx="44" ry="16" transform="rotate(60 60 60)"/><ellipse cx="60" cy="60" rx="44" ry="16" transform="rotate(-60 60 60)"/>',
  health:'<path d="M60 100S18 76 18 46a21 21 0 0 1 42-7 21 21 0 0 1 42 7c0 30-42 54-42 54z"/><path d="M26 60h20l7-13 9 26 7-13h25"/>',
  climate:'<path d="M28 94C22 50 50 22 100 20c0 52-28 78-66 74z"/><path d="M28 94c17-23 36-42 58-57"/><path d="M50 74h18M62 58h14"/>',
  weather:'<path d="M36 72a19 19 0 0 1 2-38 25 25 0 0 1 48 6 16 16 0 0 1 0 32z"/><path d="M44 84l-6 14M60 84l-6 14M76 84l-6 14"/>',
  disaster:'<path d="M60 16 106 100H14z"/><path d="M60 46v28"/><circle cx="60" cy="87" r="3"/>',
  markets:'<path d="M18 102h86M18 18v84"/><path d="M30 92V74M46 92V64M62 92V70M78 92V52M94 92V40"/><path d="m28 60 20-18 16 12 32-30"/><path d="M82 24h14v14"/>',
  economy:'<circle cx="60" cy="60" r="42"/><path d="M42 38h36M42 50h36M50 38c20 0 20 26 0 26h-6l26 22"/>',
  energy:'<path d="M66 12 28 66h28l-6 42 40-56H62z"/>',
  business:'<rect x="16" y="40" width="88" height="56" rx="6"/><path d="M46 40v-8a6 6 0 0 1 6-6h16a6 6 0 0 1 6 6v8M16 64h88M53 64v9h14v-9"/>',
  justice:'<path d="M60 18v80M38 100h44M26 32h68"/><path d="m26 32-13 30h26zM94 32 81 62h26z"/><path d="M13 62a13 8 0 0 0 26 0M81 62a13 8 0 0 0 26 0"/><circle cx="60" cy="18" r="4"/>',
  crime:'<path d="M60 14 26 27v26c0 25 15 39 34 51 19-12 34-26 34-51V27z"/><path d="M60 38v18l12 8"/><circle cx="60" cy="56" r="22"/>',
  defence:'<path d="M60 14 26 27v26c0 25 15 39 34 51 19-12 34-26 34-51V27z"/><path d="m60 38 6 12 13 2-9 9 2 13-12-6-12 6 2-13-9-9 13-2z"/>',
  transport:'<path d="M60 12c4 0 6 4 6 10v22l36 21v9l-36-11v21l11 8v7l-17-4-17 4v-7l11-8V63L18 74v-9l36-21V22c0-6 2-10 6-10z"/>',
  film:'<rect x="20" y="50" width="80" height="48" rx="4"/><path d="m20 50 74-22 4 14-78 8z"/><path d="m38 45 6-14M58 39l6-14M78 33l6-14M20 64h80"/>',
  streaming:'<rect x="16" y="24" width="88" height="60" rx="6"/><path d="M52 41v26l22-13z"/><path d="M42 100h36M60 84v16"/>',
  music:'<path d="M46 86V30l48-11v56"/><circle cx="35" cy="86" r="11"/><circle cx="83" cy="75" r="11"/><path d="m46 44 48-11"/>',
  education:'<path d="M60 24 10 47l50 23 50-23z"/><path d="M30 57v21c0 8 13 15 30 15s30-7 30-15V57"/><path d="M106 49v28"/>',
  agriculture:'<path d="M60 106V28"/><path d="M60 42c-11-2-15-11-15-20 11 2 15 11 15 20zm0 0c11-2 15-11 15-20-11 2-15 11-15 20zM60 62c-11-2-15-11-15-20 11 2 15 11 15 20zm0 0c11-2 15-11 15-20-11 2-15 11-15 20zM60 82c-11-2-15-11-15-20 11 2 15 11 15 20zm0 0c11-2 15-11 15-20-11 2-15 11-15 20z"/>',
  factcheck:'<circle cx="52" cy="52" r="32"/><path d="m75 75 27 27"/><path d="m37 52 11 11 21-21"/>',
  india:'<path d="M14 44 60 18l46 26z"/><path d="M22 50h76M20 96h80M12 104h96"/><path d="M32 56v34M50 56v34M70 56v34M88 56v34"/><circle cx="60" cy="34" r="5"/><path d="M60 29v10M55 34h10"/>',
  news:'<rect x="18" y="22" width="74" height="78" rx="4"/><path d="M92 40h10v54a6 6 0 0 1-6 6h-4"/><rect x="28" y="34" width="54" height="18" rx="2"/><path d="M28 64h54M28 75h54M28 86h36"/>',
};

/* label, gradient (dark → light), accent */
const NEWS_TOPIC = {
  election:   ['ELECTIONS & POLITICS', '#2a2149', '#5a4a8f', '#c9b8ff'],
  government: ['GOVERNMENT & POLICY',  '#1f2d45', '#4a5f86', '#a9c4ff'],
  world:      ['WORLD',                '#152c42', '#3c6a8e', '#9fd3ff'],
  diplomacy:  ['DIPLOMACY',            '#1b2b47', '#43618f', '#b4ccff'],
  cricket:    ['CRICKET',              '#173a2a', '#3f7d55', '#c6f0a8'],
  football:   ['FOOTBALL',             '#14382f', '#347865', '#a8f0d6'],
  sports:     ['SPORTS',               '#1d3a2b', '#4b7d55', '#d8f3a0'],
  ai:         ['ARTIFICIAL INTELLIGENCE', '#1a1f45', '#46468f', '#b9b4ff'],
  cyber:      ['CYBERSECURITY',        '#0f2a36', '#24606f', '#7ff0e4'],
  technology: ['TECHNOLOGY',           '#1c2b46', '#3f5f8d', '#9ec3ff'],
  mobile:     ['GADGETS & DEVICES',    '#202a40', '#4b5c82', '#b0c8f5'],
  space:      ['SPACE',                '#0e1430', '#2f3c78', '#ffd38a'],
  science:    ['SCIENCE',              '#16343c', '#33707c', '#9ff0f0'],
  health:     ['HEALTH',               '#3b1c26', '#8a4152', '#ffb3c1'],
  climate:    ['CLIMATE & ENVIRONMENT','#173627', '#3f7a52', '#b6f2a2'],
  weather:    ['WEATHER',              '#1b2f45', '#4c6f92', '#bfe2ff'],
  disaster:   ['DISASTER & EMERGENCY', '#40201a', '#8f4a30', '#ffc27a'],
  markets:    ['MARKETS',              '#14322e', '#2f6f63', '#8ff0c6'],
  economy:    ['ECONOMY & FINANCE',    '#33291c', '#7c6440', '#ffd99a'],
  energy:     ['ENERGY',               '#382a12', '#866424', '#ffe07a'],
  business:   ['BUSINESS',             '#2f2a26', '#6f6252', '#f0d6b4'],
  justice:    ['LAW & COURTS',         '#2a2433', '#5e5470', '#ddc9ff'],
  crime:      ['CRIME & SAFETY',       '#2c1f24', '#6a4650', '#ffc0c8'],
  defence:    ['DEFENCE & SECURITY',   '#25301f', '#55663f', '#d9eda0'],
  transport:  ['TRANSPORT & TRAVEL',   '#182d44', '#3d668f', '#a8d8ff'],
  film:       ['FILM & ENTERTAINMENT', '#341f37', '#764a78', '#f5b8ff'],
  streaming:  ['TV & STREAMING',       '#2b1f3c', '#5f4a86', '#d3c0ff'],
  music:      ['MUSIC',                '#3a1f33', '#844a73', '#ffb8e4'],
  education:  ['EDUCATION',            '#1f2c40', '#4a6286', '#c4d8ff'],
  agriculture:['AGRICULTURE',          '#33331a', '#76763a', '#f0f0a0'],
  factcheck:  ['FACT CHECK',           '#3a2816', '#8a5d2a', '#ffd08a'],
  india:      ['INDIA',                '#3e2418', '#93582e', '#ffcf9a'],
  news:       ['NEWS',                 '#1e2a3a', '#465a74', '#c8d6ea'],
};

/* Ordered: the first matching rule wins, so specific topics come first. */
const NEWS_TOPIC_RULES = [
  ['cricket',    /\b(cricket|ipl|bcci|odi|t20|test match|wicket|batsman|batter|bowler|innings|kohli|rohit sharma|bumrah|ashes|ranji)\b/],
  ['football',   /\b(football|soccer|fifa|uefa|premier league|la liga|champions league|isl|messi|ronaldo|goalkeeper)\b/],
  ['ai',         /\b(ai|a\.i\.|artificial intelligence|chatgpt|openai|gemini|llm|machine learning|deepfake|generative|chatbot|neural)\b/],
  ['cyber',      /\b(cyber|hack|hacker|hacked|ransomware|malware|phishing|data breach|breach|cybersecurity|scam call|fraud app|spyware)\b/],
  ['space',      /\b(space|isro|nasa|spacex|rocket|satellite|moon|lunar|mars|orbit|astronaut|chandrayaan|gaganyaan|galaxy|telescope|asteroid)\b/],
  ['disaster',   /\b(earthquake|tremor|landslide|cloudburst|tsunami|wildfire|blaze|fire breaks|explosion|blast|collapse|stampede|derail|avalanche|disaster|rescue operation)\b/],
  ['weather',    /\b(rain|rainfall|monsoon|cyclone|storm|flood|floods|snow|snowfall|imd|heatwave|heat wave|cold wave|fog|weather|thunderstorm|hailstorm)\b/],
  ['climate',    /\b(climate|emission|emissions|carbon|pollution|aqi|air quality|environment|wildlife|forest|biodiversity|cop\d+|net zero|glacier)\b/],
  ['health',     /\b(health|hospital|doctor|disease|virus|vaccine|covid|cancer|dengue|malaria|medical|medicine|outbreak|who\b|patients?|aiims|mental health|nutrition)\b/],
  ['election',   /\b(election|elections|poll|polls|vote|votes|voting|voter|ballot|campaign|bjp|congress party|aap|candidate|constituency|assembly polls|lok sabha polls|exit poll)\b/],
  ['justice',    /\b(court|supreme court|high court|judge|verdict|bail|lawsuit|petition|hearing|tribunal|cji|legal|law ministry)\b/],
  ['crime',      /\b(police|arrest|arrested|murder|killed|crime|robbery|theft|kidnap|fir|probe|investigation|cbi|ed raid|accused|smuggling|drugs)\b/],
  ['defence',    /\b(army|military|defence|defense|troops|missile|terror|terrorist|militant|encounter|border|ceasefire|war|navy|air force|drone strike|soldiers?)\b/],
  ['markets',    /\b(sensex|nifty|stock|stocks|shares|market|markets|ipo|nasdaq|dow|investors?|bse|nse|crypto|bitcoin|trading)\b/],
  ['economy',    /\b(economy|gdp|inflation|rbi|interest rate|repo rate|budget|tax|gst|rupee|bank|banking|fiscal|recession|loan|finance minister|imf|world bank)\b/],
  ['energy',     /\b(energy|oil|crude|petrol|diesel|fuel|gas|power plant|electricity|solar|renewable|nuclear|coal|grid|ev battery)\b/],
  ['transport',  /\b(flight|airline|airport|aviation|railway|train|metro|highway|road accident|traffic|vande bharat|airways|indigo|air india|shipping|port)\b/],
  ['mobile',     /\b(iphone|smartphone|phone|android|samsung|pixel|gadget|laptop|tablet|wearable|launch price|5g)\b/],
  ['music',      /\b(music|song|album|singer|concert|grammy|band|rapper|soundtrack|tour)\b/],
  ['streaming',  /\b(netflix|prime video|streaming|ott|series|web series|tv show|television|hotstar|youtube)\b/],
  ['film',       /\b(film|movie|cinema|box office|bollywood|hollywood|actor|actress|director|trailer|oscar|oscars|release date)\b/],
  ['education',  /\b(school|college|university|exam|exams|students?|neet|jee|cbse|education|admission|results declared|scholarship)\b/],
  ['agriculture',/\b(farmer|farmers|agriculture|crop|crops|harvest|msp|wheat|paddy|kharif|rabi|irrigation)\b/],
  ['diplomacy',  /\b(summit|diplomat|diplomatic|bilateral|treaty|united nations|un\b|g20|g7|brics|foreign minister|embassy|talks|sanctions)\b/],
  ['government', /\b(government|minister|ministry|parliament|cabinet|policy|scheme|bill|lok sabha|rajya sabha|governor|chief minister|prime minister|president)\b/],
  ['science',    /\b(science|scientists?|research|study finds|study|discovery|physics|chemistry|biology|quantum|species|fossil|genome)\b/],
  ['technology', /\b(tech|technology|software|app|apps|startup|internet|google|microsoft|apple|meta|semiconductor|chip|cloud|digital)\b/],
  ['sports',     /\b(sport|sports|match|tournament|olympic|olympics|medal|tennis|hockey|badminton|kabaddi|athlete|championship|league|cup|chess|f1|formula 1)\b/],
];

const NEWS_CATEGORY_TOPIC = {
  'Fact Check':'factcheck', India:'india', Technology:'technology', World:'world',
  Science:'science', Business:'business', Sports:'sports', Entertainment:'film',
  Space:'space', Climate:'climate',
};

function newsTopicFor(category, text = '') {
  if (category === 'Fact Check') return 'factcheck';
  const hay = ` ${String(text || '').toLowerCase()} `;
  for (const [topic, rule] of NEWS_TOPIC_RULES) if (rule.test(hay)) return topic;
  return NEWS_CATEGORY_TOPIC[category] || 'news';
}

function newsHash(value) {
  let h = 2166136261;
  for (const ch of String(value)) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); }
  return h >>> 0;
}

function makeImage(category, seed = 1, text = '') {
  const topic = newsTopicFor(category, text);
  const [label, dark, light, accent] = NEWS_TOPIC[topic] || NEWS_TOPIC.news;
  const icon = NEWS_ICON[topic] || NEWS_ICON.news;
  const h = newsHash(`${topic}|${seed}|${text}`);
  const angle = 20 + (h % 50);
  const wmX = 470 + (h % 120), wmY = -60 + ((h >> 8) % 90);
  const glowX = 250 + ((h >> 4) % 300);
  let sub = String(category || 'News').toUpperCase().replace(/[^A-Z &]/g, '').trim();
  if (!sub || sub === label) sub = 'TRUTHSCAN';
  const xml = value => value.replace(/&/g, '&amp;');
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="450" viewBox="0 0 800 450">
  <defs>
    <linearGradient id="bg" gradientTransform="rotate(${angle} .5 .5)"><stop offset="0" stop-color="${dark}"/><stop offset="1" stop-color="${light}"/></linearGradient>
    <radialGradient id="glow" cx="${glowX}" cy="200" r="260" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="${accent}" stop-opacity=".30"/><stop offset="1" stop-color="${accent}" stop-opacity="0"/></radialGradient>
    <linearGradient id="shade" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#000" stop-opacity=".55"/><stop offset=".55" stop-color="#000" stop-opacity="0"/></linearGradient>
    <pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.3" fill="#fff" fill-opacity=".07"/></pattern>
  </defs>
  <rect width="800" height="450" fill="url(#bg)"/>
  <rect width="800" height="450" fill="url(#dots)"/>
  <rect width="800" height="450" fill="url(#glow)"/>
  <g transform="translate(${wmX} ${wmY}) scale(3.4)" fill="none" stroke="#fff" stroke-opacity=".07" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${icon}</g>
  <circle cx="400" cy="196" r="118" fill="#fff" fill-opacity=".06" stroke="${accent}" stroke-opacity=".35" stroke-width="2"/>
  <circle cx="400" cy="196" r="146" fill="none" stroke="#fff" stroke-opacity=".08" stroke-width="1.5" stroke-dasharray="3 9"/>
  <g transform="translate(400 196) scale(1.55) translate(-60 -60)" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">${icon}</g>
  <rect width="800" height="450" fill="url(#shade)"/>
  <rect x="40" y="368" width="34" height="4" rx="2" fill="${accent}"/>
  <text x="40" y="402" font-family="Inter, Segoe UI, Helvetica, Arial, sans-serif" font-size="26" font-weight="700" letter-spacing="2.5" fill="#fff">${xml(label)}</text>
  <text x="40" y="426" font-family="Inter, Segoe UI, Helvetica, Arial, sans-serif" font-size="12.5" font-weight="600" letter-spacing="2" fill="#fff" fill-opacity=".68">${xml(sub)}</text>
</svg>`;
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}

/* Swap to the topic illustration when a publisher image fails, or when it
   is only a tracking pixel / tiny logo rather than a real news photo. */
function newsImageFallback(img) {
  const fallback = img && img.dataset ? img.dataset.fallback : '';
  if (!fallback || img.dataset.fallbackApplied === '1') return;
  img.dataset.fallbackApplied = '1';
  img.src = fallback;
  img.classList.add('is-topic-art');
}

function newsImageCheck(img) {
  if (!img || img.dataset.fallbackApplied === '1') return;
  if (img.naturalWidth && (img.naturalWidth < 120 || img.naturalHeight < 68)) newsImageFallback(img);
}

/* =====================================================================
   ARTICLES — each has a fully pre-baked simulated AI analysis.
   ===================================================================== */
const ARTICLES = [
  {
    id: 'a1',
    category: 'Technology',
    headline: 'New AI Technology Could Transform Education Worldwide',
    description: 'Researchers unveil an adaptive learning system that personalizes lessons in real time, sparking debate among educators.',
    source: 'Example News Network',
    author: 'John Example',
    time: '2 hours ago',
    date: 'Sep 30, 2026',
    trending: true,
    topics: ['#AI', '#Technology', '#Education'],
    keywords: ['ai', 'technology', 'education', 'learning', 'teacher', 'student', 'system'],
    body: [
      'A team of researchers has unveiled what they describe as a breakthrough adaptive learning platform that uses artificial intelligence to tailor lessons to each individual student in real time. The system, currently in a limited pilot, reportedly adjusts difficulty, pacing, and examples based on a learner\'s responses.',
      'Supporters say the approach could help close achievement gaps by giving every student a personalized tutor. Early pilot data from a handful of classrooms suggests improved engagement, though the sample sizes remain small and results have not yet been peer reviewed.',
      'Some observers have made far bolder claims, suggesting the technology is already being used worldwide and could completely replace teachers within a few years. Education experts caution that such statements outpace the available evidence and that human instruction remains central to learning.',
      'The developers acknowledge open questions around data privacy, algorithmic bias, and long-term learning outcomes. Independent studies will be needed before any broad conclusions can be drawn.'
    ],
    analysis: {
      score: 72,
      verdict: 'LIKELY CREDIBLE',
      confidence: 'MEDIUM',
      summary: 'The article contains several factual claims. Some have supporting information, while others require additional verification. The article also uses emotionally charged language in places, which slightly lowers the credibility score.',
      claims: [
        { text: 'Scientists developed a new AI system that personalizes lessons in real time.', status: 'support', note: 'Supporting information found. Consistent with named research pilots and public statements from the development team.' },
        { text: 'The technology is already being used worldwide.', status: 'warn', note: 'Needs verification. The article references a limited pilot, not global deployment. This broader claim is unsupported.' },
        { text: 'It will completely replace teachers.', status: 'warn', note: 'Potentially exaggerated. This is presented as speculation and contradicted by education experts quoted in the same article.' },
      ],
      language: [
        { label: 'Sensational Language', value: 62 },
        { label: 'Clickbait Indicators', value: 48 },
        { label: 'Emotional Language', value: 55 },
        { label: 'Exaggerated Claims', value: 58 },
      ],
      langNote: 'The article mixes measured reporting with a few sensational phrases ("transform," "completely replace"). The strongest claims are attributed to unnamed observers rather than the researchers themselves.',
      sourceAnalysis: {
        source: 'Example News Network', author: 'John Example', published: '2 hours ago',
        transparency: 'ok', citations: 'warn', original: 'unknown'
      },
      evidence: [
        { stage: 'CLAIM', status: 'support', text: 'Adaptive AI tutor personalizes lessons.' },
        { stage: 'EVIDENCE', status: 'warn', text: 'Small pilot data, not yet peer reviewed.' },
        { stage: 'SOURCE', status: 'support', text: 'Named research team, on-record statements.' },
        { stage: 'COMPARISON', status: 'warn', text: 'Broader "worldwide use" claim not corroborated.' },
        { stage: 'AI ASSESSMENT', status: 'support', text: 'Core story plausible; some claims overstated.' },
      ],
      verify: ['Original source', 'Publication date', 'Author', 'Supporting evidence', 'Independent reports'],
    },
  },
  {
    id: 'a2',
    category: 'Space',
    headline: 'Astronomers Detect Unusual Signals From a Distant Star System',
    description: 'A new telescope survey captures repeating radio bursts, prompting careful analysis and cautious optimism among scientists.',
    source: 'Orbital Science Daily',
    author: 'Dr. Aria Vance',
    time: '5 hours ago',
    date: 'Sep 30, 2026',
    trending: true,
    topics: ['#Space', '#Science', '#Astronomy'],
    keywords: ['space', 'star', 'signal', 'astronomy', 'telescope', 'radio', 'science', 'discovery', 'galaxy'],
    body: [
      'Astronomers using a next-generation radio telescope array report the detection of a series of repeating fast radio bursts originating from a distant star system. The signals, catalogued over several weeks, show a regularity that has intrigued the research community.',
      'The team emphasizes that fast radio bursts are a known astrophysical phenomenon and that natural explanations — such as highly magnetized neutron stars — remain the leading hypotheses. The data has been submitted for peer review.',
      'Multiple independent observatories are being asked to confirm the detection. Researchers stress the importance of replication before drawing conclusions, and note that extraordinary claims require extraordinary evidence.'
    ],
    analysis: {
      score: 86,
      verdict: 'LIKELY CREDIBLE',
      confidence: 'HIGH',
      summary: 'The article reports a specific, verifiable observation and appropriately frames uncertainty. Claims are attributed to named researchers and the data is described as submitted for peer review, which raises the credibility score.',
      claims: [
        { text: 'Repeating radio bursts were detected from a distant star system.', status: 'support', note: 'Supporting information found. Consistent with a catalogued observation and named observatory.' },
        { text: 'Natural sources remain the leading explanation.', status: 'support', note: 'Supported by the scientific consensus on fast radio bursts.' },
        { text: 'Independent observatories are being asked to confirm.', status: 'unclear', note: 'Plausible and standard practice, but confirmation is pending at time of writing.' },
      ],
      language: [
        { label: 'Sensational Language', value: 24 },
        { label: 'Clickbait Indicators', value: 18 },
        { label: 'Emotional Language', value: 21 },
        { label: 'Exaggerated Claims', value: 15 },
      ],
      langNote: 'Language is measured and scientific. The article avoids over-claiming and explicitly frames uncertainty, which is a strong credibility signal.',
      sourceAnalysis: {
        source: 'Orbital Science Daily', author: 'Dr. Aria Vance', published: '5 hours ago',
        transparency: 'ok', citations: 'ok', original: 'ok'
      },
      evidence: [
        { stage: 'CLAIM', status: 'support', text: 'Repeating radio bursts detected.' },
        { stage: 'EVIDENCE', status: 'support', text: 'Catalogued over weeks; data submitted for review.' },
        { stage: 'SOURCE', status: 'support', text: 'Named telescope array and lead researcher.' },
        { stage: 'COMPARISON', status: 'unclear', text: 'Independent confirmation still pending.' },
        { stage: 'AI ASSESSMENT', status: 'support', text: 'Well-sourced, appropriately cautious report.' },
      ],
      verify: ['Original source', 'Peer-review status', 'Independent confirmation', 'Author credentials'],
    },
  },
  {
    id: 'a3',
    category: 'World',
    headline: 'Viral Social Media Claim About Global Water Ban Spreads Rapidly',
    description: 'A widely shared post alleges an imminent worldwide restriction on bottled water. Officials say no such policy exists.',
    source: 'TrendWire',
    author: 'Anonymous Contributor',
    time: '1 hour ago',
    date: 'Sep 30, 2026',
    trending: true,
    topics: ['#WorldNews', '#Misinformation'],
    keywords: ['world', 'water', 'ban', 'viral', 'social', 'claim', 'policy', 'global'],
    body: [
      'A post circulating across social platforms claims that governments will impose a sweeping worldwide ban on bottled water starting next month. The message has been shared hundreds of thousands of times, often accompanied by urgent, alarming captions.',
      'No official body has announced such a policy. The post cites an unnamed "leaked document" that could not be located or verified, and links lead to pages that have since been removed.',
      'Fact-checking organizations note the claim recycles language from previous hoaxes. Experts urge readers to check original government sources before sharing.'
    ],
    analysis: {
      score: 34,
      verdict: 'NEEDS VERIFICATION',
      confidence: 'MEDIUM',
      summary: 'The article describes a viral claim that lacks a verifiable original source. The underlying claim relies on an unnamed leaked document, uses urgent emotional language, and could not be corroborated by any official body.',
      claims: [
        { text: 'A worldwide ban on bottled water will begin next month.', status: 'contradict', note: 'No official announcement exists. Contradicted by the absence of any verifiable policy or government source.' },
        { text: 'A leaked document proves the policy.', status: 'warn', note: 'Needs verification. The referenced document is unnamed and could not be located.' },
        { text: 'The post has been shared widely.', status: 'support', note: 'Plausible and consistent with observed sharing metrics — but virality is not evidence of accuracy.' },
      ],
      language: [
        { label: 'Sensational Language', value: 88 },
        { label: 'Clickbait Indicators', value: 82 },
        { label: 'Emotional Language', value: 79 },
        { label: 'Exaggerated Claims', value: 74 },
      ],
      langNote: 'The claim relies heavily on urgency and alarm ("imminent," "act now"), a common pattern in misleading content. Sourcing is anonymous and unverifiable.',
      sourceAnalysis: {
        source: 'TrendWire', author: 'Anonymous Contributor', published: '1 hour ago',
        transparency: 'warn', citations: 'bad', original: 'unknown'
      },
      evidence: [
        { stage: 'CLAIM', status: 'contradict', text: 'Imminent global bottled-water ban.' },
        { stage: 'EVIDENCE', status: 'contradict', text: 'No verifiable document or policy exists.' },
        { stage: 'SOURCE', status: 'warn', text: 'Anonymous author; removed links.' },
        { stage: 'COMPARISON', status: 'warn', text: 'Recycles language from prior hoaxes.' },
        { stage: 'AI ASSESSMENT', status: 'warn', text: 'High risk of misinformation — verify before sharing.' },
      ],
      verify: ['Original source', 'Official government pages', 'Author identity', 'Independent fact-checks', 'Publication date'],
    },
  },
  {
    id: 'a4',
    category: 'Sports',
    headline: 'Underdog Club Stuns League Leaders in Late Comeback Thriller',
    description: 'A dramatic three-goal second half sees a rising team overturn the favorites in front of a record home crowd.',
    source: 'Global Sports Report',
    author: 'Marcus Lane',
    time: '3 hours ago',
    date: 'Sep 30, 2026',
    trending: true,
    topics: ['#Sports', '#Football'],
    keywords: ['sports', 'football', 'match', 'goal', 'team', 'league', 'club', 'game', 'player'],
    body: [
      'In one of the most dramatic matches of the season, an underdog club overturned a two-goal deficit to defeat the league leaders in a late comeback. The winning goal arrived deep into stoppage time before a record home crowd.',
      'Post-match statistics confirm the scoreline and the attendance figure, both published by the league. The manager praised the squad\'s resilience in a televised interview.',
      'Analysts note the result reshapes the title race, though several fixtures remain. Official standings have been updated to reflect the outcome.'
    ],
    analysis: {
      score: 90,
      verdict: 'LIKELY CREDIBLE',
      confidence: 'HIGH',
      summary: 'A straightforward sports report with verifiable, official statistics. The scoreline, attendance, and standings are corroborated by league data, and quotes are attributed to on-record interviews.',
      claims: [
        { text: 'The underdog club overturned a two-goal deficit to win.', status: 'support', note: 'Supported by official match report and published scoreline.' },
        { text: 'The match drew a record home crowd.', status: 'support', note: 'Attendance figure published by the league.' },
        { text: 'The result reshapes the title race.', status: 'unclear', note: 'Reasonable analysis, but a subjective projection rather than a hard fact.' },
      ],
      language: [
        { label: 'Sensational Language', value: 38 },
        { label: 'Clickbait Indicators', value: 22 },
        { label: 'Emotional Language', value: 44 },
        { label: 'Exaggerated Claims', value: 19 },
      ],
      langNote: 'Some dramatic framing ("stuns," "thriller") is typical of sports writing and does not undermine the factual core, which is well documented.',
      sourceAnalysis: {
        source: 'Global Sports Report', author: 'Marcus Lane', published: '3 hours ago',
        transparency: 'ok', citations: 'ok', original: 'ok'
      },
      evidence: [
        { stage: 'CLAIM', status: 'support', text: 'Late comeback victory.' },
        { stage: 'EVIDENCE', status: 'support', text: 'Official scoreline and attendance.' },
        { stage: 'SOURCE', status: 'support', text: 'Named reporter; televised quotes.' },
        { stage: 'COMPARISON', status: 'support', text: 'Matches league standings update.' },
        { stage: 'AI ASSESSMENT', status: 'support', text: 'Factually solid, well-attributed report.' },
      ],
      verify: ['Official league data', 'Match report', 'Publication date'],
    },
  },
  {
    id: 'a5',
    category: 'Business',
    headline: 'Startup Claims Its Chip Will Make All Competitors Obsolete Overnight',
    description: 'A funding-round press release promises revolutionary performance, but independent benchmarks are not yet available.',
    source: 'MarketPulse Wire',
    author: 'PR Desk',
    time: '6 hours ago',
    date: 'Sep 30, 2026',
    trending: false,
    topics: ['#Business', '#Technology'],
    keywords: ['business', 'startup', 'chip', 'funding', 'market', 'company', 'technology', 'investment'],
    body: [
      'A semiconductor startup announced a new processor it claims will "make all competitors obsolete overnight," timed alongside a major funding round. The press release cites internal tests showing dramatic performance gains.',
      'No independent benchmarks have been published, and the specific test conditions are not disclosed. Industry analysts note that internal figures often differ from real-world results.',
      'The company has not yet shipped the product. Several claims about market impact are framed as projections rather than demonstrated outcomes.'
    ],
    analysis: {
      score: 46,
      verdict: 'NEEDS VERIFICATION',
      confidence: 'MEDIUM',
      summary: 'This article is based largely on a company press release. The central performance claims rely on undisclosed internal testing, use promotional language, and lack independent verification, which lowers the credibility score.',
      claims: [
        { text: 'The chip will make all competitors obsolete overnight.', status: 'warn', note: 'Potentially exaggerated. Promotional framing with no independent evidence.' },
        { text: 'Internal tests show dramatic performance gains.', status: 'warn', note: 'Needs verification. Test conditions are undisclosed and not independently reproduced.' },
        { text: 'The company completed a major funding round.', status: 'support', note: 'Plausible and commonly verifiable through filings and investor statements.' },
      ],
      language: [
        { label: 'Sensational Language', value: 76 },
        { label: 'Clickbait Indicators', value: 64 },
        { label: 'Emotional Language', value: 51 },
        { label: 'Exaggerated Claims', value: 81 },
      ],
      langNote: 'Superlatives like "obsolete overnight" and "revolutionary" are hallmarks of marketing copy. The absence of independent benchmarks is a notable gap.',
      sourceAnalysis: {
        source: 'MarketPulse Wire', author: 'PR Desk', published: '6 hours ago',
        transparency: 'warn', citations: 'warn', original: 'unknown'
      },
      evidence: [
        { stage: 'CLAIM', status: 'warn', text: 'Revolutionary, market-ending performance.' },
        { stage: 'EVIDENCE', status: 'warn', text: 'Internal, undisclosed test conditions.' },
        { stage: 'SOURCE', status: 'warn', text: 'Press release / PR desk byline.' },
        { stage: 'COMPARISON', status: 'unclear', text: 'No independent benchmarks yet.' },
        { stage: 'AI ASSESSMENT', status: 'warn', text: 'Treat as promotional until verified.' },
      ],
      verify: ['Independent benchmarks', 'Funding filings', 'Original source', 'Author / PR disclosure'],
    },
  },
  {
    id: 'a6',
    category: 'Science',
    headline: 'Study Suggests Common Habit May Dramatically Extend Lifespan',
    description: 'A new paper links a daily routine to longevity, but experts warn correlation is not causation.',
    source: 'HealthField Journal',
    author: 'Dr. Nadia Roy',
    time: '8 hours ago',
    date: 'Sep 30, 2026',
    trending: true,
    topics: ['#Science', '#Health'],
    keywords: ['science', 'study', 'health', 'lifespan', 'research', 'habit', 'longevity', 'medical'],
    body: [
      'A newly published observational study reports an association between a common daily habit and longer lifespan among participants tracked over several years. The paper appears in a peer-reviewed journal.',
      'The authors are careful to note that the study shows correlation, not causation, and that unmeasured factors could explain the link. Some headlines about the study have overstated the findings.',
      'Independent scientists say the result is interesting but preliminary, and call for randomized trials before any health recommendations are made.'
    ],
    analysis: {
      score: 63,
      verdict: 'NEEDS VERIFICATION',
      confidence: 'MEDIUM',
      summary: 'The underlying study appears legitimate and peer reviewed, but popular framing overstates it. The core finding is correlational, and stronger causal claims in circulation require additional verification.',
      claims: [
        { text: 'A daily habit is associated with longer lifespan.', status: 'support', note: 'Supported by a peer-reviewed observational study.' },
        { text: 'The habit dramatically extends lifespan.', status: 'warn', note: 'Potentially exaggerated. The study shows correlation, not proven causation.' },
        { text: 'People should adopt the habit for longevity.', status: 'warn', note: 'Needs verification. Authors explicitly caution against recommendations pending trials.' },
      ],
      language: [
        { label: 'Sensational Language', value: 69 },
        { label: 'Clickbait Indicators', value: 58 },
        { label: 'Emotional Language', value: 47 },
        { label: 'Exaggerated Claims', value: 66 },
      ],
      langNote: 'The word "dramatically" and cause-implying phrasing exceed what an observational study can support. The source paper itself is more measured than the headline.',
      sourceAnalysis: {
        source: 'HealthField Journal', author: 'Dr. Nadia Roy', published: '8 hours ago',
        transparency: 'ok', citations: 'ok', original: 'warn'
      },
      evidence: [
        { stage: 'CLAIM', status: 'support', text: 'Habit correlated with longevity.' },
        { stage: 'EVIDENCE', status: 'warn', text: 'Observational; causation not established.' },
        { stage: 'SOURCE', status: 'support', text: 'Peer-reviewed journal, named author.' },
        { stage: 'COMPARISON', status: 'warn', text: 'Popular headlines overstate findings.' },
        { stage: 'AI ASSESSMENT', status: 'warn', text: 'Real study, exaggerated retelling.' },
      ],
      verify: ['Original paper', 'Study design (observational vs trial)', 'Independent reports', 'Author', 'Publication date'],
    },
  },
  {
    id: 'a7',
    category: 'Entertainment',
    headline: 'Beloved Franchise Announces Surprise Return After a Decade',
    description: 'Studio confirms a new installment with returning cast, ending years of fan speculation.',
    source: 'ScreenBeat',
    author: 'Priya Menon',
    time: '10 hours ago',
    date: 'Sep 30, 2026',
    trending: false,
    topics: ['#Entertainment', '#Film'],
    keywords: ['entertainment', 'film', 'movie', 'franchise', 'studio', 'cast', 'show', 'series'],
    body: [
      'A major studio has officially confirmed a new installment in a beloved franchise, more than a decade after the last release. The announcement, made at a public event, includes the return of several original cast members.',
      'Details such as the release window and plot remain limited, and the studio says more will be shared later. The confirmation itself is on the record and widely reported.',
      'Fan reaction has been enthusiastic. A few unofficial accounts have circulated unverified plot details that the studio has not confirmed.'
    ],
    analysis: {
      score: 78,
      verdict: 'LIKELY CREDIBLE',
      confidence: 'MEDIUM',
      summary: 'The core announcement is officially confirmed and widely reported, supporting credibility. Some surrounding plot details come from unofficial accounts and remain unverified.',
      claims: [
        { text: 'The studio confirmed a new installment.', status: 'support', note: 'Supported by an on-record announcement at a public event.' },
        { text: 'Original cast members are returning.', status: 'support', note: 'Confirmed as part of the official announcement.' },
        { text: 'Specific plot details have been revealed.', status: 'warn', note: 'Needs verification. Circulating plot claims come from unofficial accounts.' },
      ],
      language: [
        { label: 'Sensational Language', value: 41 },
        { label: 'Clickbait Indicators', value: 39 },
        { label: 'Emotional Language', value: 52 },
        { label: 'Exaggerated Claims', value: 30 },
      ],
      langNote: 'Enthusiastic tone is typical of entertainment coverage. The verified core (the announcement) is clearly separated from unverified fan speculation.',
      sourceAnalysis: {
        source: 'ScreenBeat', author: 'Priya Menon', published: '10 hours ago',
        transparency: 'ok', citations: 'warn', original: 'ok'
      },
      evidence: [
        { stage: 'CLAIM', status: 'support', text: 'New installment confirmed.' },
        { stage: 'EVIDENCE', status: 'support', text: 'Public event announcement.' },
        { stage: 'SOURCE', status: 'support', text: 'Named outlet and reporter.' },
        { stage: 'COMPARISON', status: 'warn', text: 'Plot leaks from unofficial accounts.' },
        { stage: 'AI ASSESSMENT', status: 'support', text: 'Announcement solid; details unconfirmed.' },
      ],
      verify: ['Official studio statement', 'Original source', 'Author', 'Independent reports'],
    },
  },
  {
    id: 'a8',
    category: 'Climate',
    headline: 'Coastal City Unveils Ambitious Plan to Cut Emissions by 2035',
    description: 'Local officials present a phased strategy backed by published targets and an independent oversight panel.',
    source: 'GreenLine News',
    author: 'Sam Okafor',
    time: '12 hours ago',
    date: 'Sep 30, 2026',
    trending: false,
    topics: ['#Climate', '#WorldNews'],
    keywords: ['climate', 'emissions', 'city', 'plan', 'environment', 'green', 'policy', 'carbon'],
    body: [
      'A coastal city has unveiled a detailed plan to substantially cut greenhouse-gas emissions by 2035, outlining phased targets across transport, buildings, and energy. The plan documents are published in full.',
      'An independent oversight panel will track progress and publish annual reports. Officials acknowledge that meeting the targets depends on funding and regional cooperation.',
      'Analysts describe the goals as ambitious but grounded, noting the plan includes measurable milestones rather than vague pledges.'
    ],
    analysis: {
      score: 81,
      verdict: 'LIKELY CREDIBLE',
      confidence: 'HIGH',
      summary: 'The plan is documented, includes measurable milestones, and will be tracked by an independent panel. Claims are specific and verifiable, though achieving the targets remains conditional on funding.',
      claims: [
        { text: 'The city published a phased emissions plan.', status: 'support', note: 'Supported by publicly available plan documents.' },
        { text: 'An independent panel will monitor progress.', status: 'support', note: 'Described with named oversight and annual reporting.' },
        { text: 'The targets will definitely be met by 2035.', status: 'unclear', note: 'Aspirational. Success is explicitly conditioned on funding and cooperation.' },
      ],
      language: [
        { label: 'Sensational Language', value: 28 },
        { label: 'Clickbait Indicators', value: 20 },
        { label: 'Emotional Language', value: 26 },
        { label: 'Exaggerated Claims', value: 23 },
      ],
      langNote: 'Language is measured and specific. The article distinguishes committed actions from conditional outcomes, a strong credibility signal.',
      sourceAnalysis: {
        source: 'GreenLine News', author: 'Sam Okafor', published: '12 hours ago',
        transparency: 'ok', citations: 'ok', original: 'ok'
      },
      evidence: [
        { stage: 'CLAIM', status: 'support', text: 'Phased 2035 emissions plan.' },
        { stage: 'EVIDENCE', status: 'support', text: 'Full plan documents published.' },
        { stage: 'SOURCE', status: 'support', text: 'Named officials and outlet.' },
        { stage: 'COMPARISON', status: 'support', text: 'Independent oversight and milestones.' },
        { stage: 'AI ASSESSMENT', status: 'support', text: 'Specific, documented, well-sourced.' },
      ],
      verify: ['Official plan documents', 'Oversight panel reports', 'Publication date', 'Independent analysis'],
    },
  },
];

// Attach generated images
ARTICLES.forEach((a, i) => { a.image = makeImage(a.category, i + 1, `${a.headline} ${a.description || ''}`); });

const TRENDING_TOPICS = ['#AI', '#Technology', '#Space', '#Science', '#WorldNews', '#Business', '#Sports', '#Climate'];

const CATEGORIES = ['All', 'India', 'Fact Check', 'Technology', 'Science', 'World', 'Business', 'Sports', 'Entertainment'];

// Seed history (demo)
const SEED_HISTORY = [
  { id: 'a1', date: 'Sep 30, 2026' },
  { id: 'a3', date: 'Sep 30, 2026' },
  { id: 'a2', date: 'Sep 29, 2026' },
];

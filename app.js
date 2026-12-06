/* ===================================================================
   TRUTHSCAN — APP LOGIC
   Live headlines, fact-check reviews, and evidence reports come from the
   FastAPI backend. Any offline fallback article remains visibly labeled.
   =================================================================== */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const app = $('#app');
const ATTRIBUTED_FALSE_VERDICT = 'RATED FALSE OR MISLEADING BY AN ATTRIBUTED FACT-CHECKER';
const THEME_STORAGE_KEY = 'truthscan_theme';
const AVAILABLE_THEMES = ['newsprint','midnight'];
function storedTheme(){
  try{
    const value=localStorage.getItem(THEME_STORAGE_KEY);
    return AVAILABLE_THEMES.includes(value)?value:'newsprint';
  }catch(_){return 'newsprint';}
}
const INITIAL_THEME=storedTheme();
document.documentElement.dataset.theme=INITIAL_THEME;

function setTheme(theme){
  const next=AVAILABLE_THEMES.includes(theme)?theme:'newsprint';
  document.documentElement.dataset.theme=next;
  if(typeof state!=='undefined')state.preferences.theme=next;
  try{localStorage.setItem(THEME_STORAGE_KEY,next);}catch(_){}
  if(typeof state!=='undefined'&&state.page==='signup')render();
  toast(next==='midnight'?'Midnight Desk theme applied':'Newsprint theme applied');
}
window.setTheme=setTheme;

const state = {
  page: 'home',
  search: { q: '', draft: '', cat: 'All', sort: 'Trending' },
  verificationHistory: [],
  user: null,
  auth: { mode: 'signup', loading: false, error: '', message: '', actionUrl: '', resetToken: '', draft: {name:'',email:''}, providers: {checked:false,password:true,google:false,meta:false,email:false,development:false,productionReady:false} },
  live: { loading: true, connected: false, warning: '', refreshedAt: null },
  rumours: { loading: true, refreshing: false, items: [], error: '', warnings: [], refreshedAt: null, recencyDays: 14 },
  reddit: { loading: true, refreshing: false, items: [], group: 'All', mode: '', error: '', warnings: [], refreshedAt: null, selectedId: '' },
  rumourOrigins: {},
  rumourSource: null,
  preferences: { theme: INITIAL_THEME },
  searchRemote: { query: '', loading: false, ids: [], bestCount: 0, relatedCount: 0, error: '', requestKey: '' },
  searchAssessment: { query: '', loading: false, result: null, error: '', requestKey: '' },
  verification: { loading: false, result: null, error: '', inputLabel: '', inputType: 'text', stage: '' },
  articleReturnPage: 'search',
  articleContext: { articleId: '', loading: false, data: null, error: '' },
  system: { ocrAvailable: false, ocrLanguages: [], checked: false },
};

const getArticle = id => ARTICLES.find(a => a.id === id);

function rememberSearchDraft(value){
  state.search.draft=String(value??'');
}
window.rememberSearchDraft=rememberSearchDraft;

function newsSearchQuery(value){
  const clean=String(value||'').trim().replace(/^#/,'').replace(/\s+/g,' ');
  if(clean.length<=1000)return clean;
  const shortened=clean.slice(0,1000);
  const boundary=shortened.lastIndexOf(' ');
  return boundary>700?shortened.slice(0,boundary):shortened;
}

function pickDiverse(items,limit){
  const chosen=[],seen=new Set();
  for(const item of items){
    const key=(item.source||'').toLowerCase();
    if(!seen.has(key)){chosen.push(item);seen.add(key);if(chosen.length===limit)return chosen;}
  }
  for(const item of items){if(!chosen.includes(item)){chosen.push(item);if(chosen.length===limit)break;}}
  return chosen;
}

function timeAgo(value){
  if(!value) return 'Recently published';
  const timestamp=new Date(value).getTime();
  if(!Number.isFinite(timestamp))return 'Recently published';
  const seconds=Math.max(0,(Date.now()-timestamp)/1000);
  if(seconds<3600) return `${Math.max(1,Math.floor(seconds/60))} min ago`;
  if(seconds<86400) return `${Math.floor(seconds/3600)} hours ago`;
  const days=Math.floor(seconds/86400);
  return days===1?'Yesterday':`${days} days ago`;
}

function liveToArticle(item, index=0){
  const allowed=['India','Fact Check','Technology','World','Science','Business','Sports','Entertainment'];
  const category=allowed.includes(item.category)?item.category:'World';
  const date=item.published_at?new Date(item.published_at):null;
  return {
    id:`live_${item.id}`,
    backendId:item.id,
    isLive:true,
    category,
    headline:item.headline,
    description:item.description || `Latest reporting from ${item.source}. Open the original publisher to read the full article.`,
    source:item.source,
    provider:item.provider,
    recognizedPublisher:Boolean(item.recognized_publisher),
    factCheckAttribution:item.fact_check_attribution||null,
    author:item.author || 'Publisher newsroom',
    time:timeAgo(item.published_at),
    date:date && !Number.isNaN(date.getTime()) ? date.toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'}) : 'Latest',
    publishedAt:item.published_at,
    trending:Boolean(item.is_trending),
    topics:[`#${category}`],
    keywords:(item.headline+' '+(item.description||'')+' '+category).toLowerCase().split(/\W+/).filter(Boolean),
    body:[item.description || 'A summary was not supplied by this feed.', 'TRUTHSCAN displays this feed summary with source attribution. Use the link below to read the complete report on the publisher’s website.'],
    image:item.image_url || makeImage(category, index+20, `${item.headline} ${item.description||''}`),
    fallbackImage:makeImage(category, index+20, `${item.headline} ${item.description||''}`),
    hasPublisherImage:Boolean(item.image_url),
    url:item.url,
    relevanceScore:item.relevance_score ?? null,
    matchType:item.match_type || null,
    feedVerdict:item.feed_verdict || 'MORE VERIFICATION NEEDED',
    feedVerdictReason:item.feed_verdict_reason || 'Run an in-app evidence check for this item.',
    analysis:null,
  };
}

function mergeLiveArticles(items){
  const mapped=items.map(liveToArticle);
  const incoming=new Set(mapped.map(a=>a.id));
  for(let i=ARTICLES.length-1;i>=0;i--){
    if(ARTICLES[i].isLive && incoming.has(ARTICLES[i].id)) ARTICLES.splice(i,1);
  }
  ARTICLES.unshift(...mapped);
  return mapped;
}

async function loadLiveNews({q='',category='All',sort='',limit=80}={}){
  const cleanQuery=q.trim().replace(/^#/,'');
  const apiSort=cleanQuery?(sort==='Newest'?'newest':sort==='Trending'?'trending':'relevant'):'trending';
  const requestKey=`${cleanQuery.toLowerCase()}|${category}|${apiSort}|${Date.now()}`;
  state.live.loading=true;
  if(cleanQuery){
    state.searchRemote={query:cleanQuery,loading:true,ids:[],bestCount:0,relatedCount:0,error:'',requestKey};
    if(state.page==='search') render();
  }
  try{
    const params=new URLSearchParams({limit:String(limit),sort:apiSort});
    if(cleanQuery) params.set('q',newsSearchQuery(cleanQuery));
    if(category && category!=='All') params.set('category',category);
    const response=await fetch(`/api/v1/news?${params}`);
    if(!response.ok) throw new Error(`API ${response.status}`);
    const payload=await response.json();
    const mapped=mergeLiveArticles(payload.articles||[]);
    if(cleanQuery && state.searchRemote.requestKey===requestKey){
      state.searchRemote={
        query:cleanQuery,
        loading:false,
        ids:mapped.map(a=>a.id),
        bestCount:payload.meta?.best_count||mapped.filter(a=>a.matchType==='best').length,
        relatedCount:payload.meta?.related_count||mapped.filter(a=>a.matchType==='related').length,
        error:'',
        requestKey,
      };
    }
    state.live={loading:false,connected:true,warning:(payload.meta?.warnings||[])[0]||'',refreshedAt:payload.meta?.refreshed_at||null};
  }catch(error){
    console.warn('Live news unavailable; using demo articles.',error);
    if(cleanQuery && state.searchRemote.requestKey===requestKey){
      state.searchRemote={query:cleanQuery,loading:false,ids:[],bestCount:0,relatedCount:0,error:'Live search is temporarily unavailable.',requestKey};
    }
    state.live={loading:false,connected:false,warning:'Live feeds are temporarily unavailable. Demo articles remain available.',refreshedAt:null};
  }
  if(['home','trending','search','analyze'].includes(state.page)) render();
}
window.loadLiveNews=loadLiveNews;

async function loadSearchAssessment(query){
  const cleanQuery=String(query||'').trim().replace(/^#/,'');
  if(!cleanQuery){
    state.searchAssessment={query:'',loading:false,result:null,error:'',requestKey:''};
    if(state.page==='search')render();
    return;
  }
  const requestKey=`${cleanQuery.toLowerCase()}|${Date.now()}`;
  state.searchAssessment={query:cleanQuery,loading:true,result:null,error:'',requestKey};
  if(state.page==='search')render();
  try{
    const response=await fetch('/api/v1/verify/text',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:cleanQuery})
    });
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(authError(payload,'Fact-check search is temporarily unavailable.'));
    if(state.searchAssessment.requestKey===requestKey){
      state.searchAssessment={query:cleanQuery,loading:false,result:payload,error:'',requestKey};
    }
  }catch(error){
    if(state.searchAssessment.requestKey===requestKey){
      state.searchAssessment={query:cleanQuery,loading:false,result:null,error:error.message||'Fact-check search is temporarily unavailable.',requestKey};
    }
  }
  if(state.page==='search')render();
}
window.loadSearchAssessment=loadSearchAssessment;

function rumourFinding(item){
  const text=`${item.headline||''} ${item.description||''}`.toLowerCase();
  if(/\b(deepfake|fake|false|falsely|fabricated|morphed|ai-generated|ai generated|did not happen|no evidence)\b/.test(text)) return {label:'DEBUNKED / FALSE CLAIM',cls:'rumour-false'};
  if(/\b(misleading|out of context|old video|old photo|unrelated|altered|satire)\b/.test(text)) return {label:'MISLEADING / CONTEXT',cls:'rumour-context'};
  if(/\b(claim is true|found to be true|authentic|genuine)\b/.test(text)) return {label:'SUPPORTED / GENUINE',cls:'rumour-supported'};
  return {label:'FACT-CHECK REVIEW',cls:'rumour-review'};
}

function feedVerdictMeta(item){
  const verdict=item.feedVerdict||item.feed_verdict||'MORE VERIFICATION NEEDED';
  const reason=item.feedVerdictReason||item.feed_verdict_reason||'Review the named publisher and available source information.';
  const factCheck=String(item.category||'').toLowerCase()==='fact check';
  if(verdict===ATTRIBUTED_FALSE_VERDICT)return {verdict,label:'EXTERNAL FACT-CHECK: FALSE OR MISLEADING',short:'EXTERNAL FACT-CHECK',icon:'✕',cls:'feed-debunked',reason};
  if(factCheck){
    const finding=rumourFinding(item);
    if(verdict==='SUPPORTED BY VERIFIED NEWS SOURCE'||finding.cls==='rumour-supported')return {verdict:'FACT-CHECK REVIEW',label:'EXTERNAL REVIEW: CLAIM SUPPORTED',short:'SUPPORTED REVIEW',icon:'✓',cls:'feed-supported',reason};
    if(finding.cls==='rumour-false'||finding.cls==='rumour-context')return {verdict:'FACT-CHECK REVIEW',label:'EXTERNAL REVIEW: NEGATIVE FINDING',short:'NEGATIVE REVIEW',icon:'✕',cls:'feed-debunked',reason};
    return {verdict:'FACT-CHECK REVIEW',label:'ATTRIBUTED FACT-CHECK REVIEW',short:'FACT-CHECK REVIEW',icon:'i',cls:'feed-review',reason};
  }
  if(verdict==='SUPPORTED BY VERIFIED NEWS SOURCE')return {verdict,label:'SUPPORTED BY VERIFIED NEWS SOURCE',short:'SUPPORTED',icon:'✓',cls:'feed-supported',reason};
  return {verdict:'NEWS REPORT',label:'NEWS · NAMED PUBLISHER',short:'NEWS',icon:'N',cls:'feed-news',reason:'This is a news report from the named publisher. A rumour or false-claim threshold is not applied to this feed card.'};
}

function feedVerdictBadge(item){
  const status=feedVerdictMeta(item);
  return `<div class="feed-verdict ${status.cls}" title="${esc(status.reason)}"><span>${status.icon}</span><b>${status.label}</b></div>`;
}

function rumourSourceDate(value){
  if(!value)return 'Public timestamp unavailable';
  const parsed=new Date(value);
  return Number.isNaN(parsed.getTime())?'Public timestamp unavailable':parsed.toLocaleString('en-IN',{day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'});
}

function rumourOriginSourceHTML(source,{earliest=false,articleId='',index=0}={}){
  const encodedId=encodeURIComponent(String(articleId||'')).replace(/'/g,'%27');
  return `<button type="button" class="circulation-source ${earliest?'earliest':''}" onclick="openRumourSource(decodeURIComponent('${encodedId}'),${Number(index)||0},${earliest?'true':'false'})" aria-label="View source details for ${esc(source.platform||'public source')}">
    <span class="circulation-platform">${esc(source.platform||'Public source')}</span>
    <span class="circulation-source-copy"><b>${esc(source.title||'Public source cited by the fact-checker')}</b><small>${source.account?`${esc(source.account)} · `:''}${esc(rumourSourceDate(source.published_at))}</small></span>
    ${earliest?'<span class="earliest-badge">EARLIEST TIMESTAMPED COPY FOUND</span>':'<span class="circulation-open">VIEW DETAILS →</span>'}
  </button>`;
}

function rumourOriginHTML(item){
  const id=String(item.id||'');
  const encodedId=encodeURIComponent(id).replace(/'/g,'%27');
  const trace=state.rumourOrigins[id];
  if(!trace){
    return `<div class="circulation-trace compact"><div><span class="circulation-kicker">CIRCULATION SOURCE</span><p>See the public post, video, or page cited as carrying this claim.</p></div><button class="trace-source-btn" type="button" onclick="loadRumourOrigins(decodeURIComponent('${encodedId}'))">TRACE PUBLIC SOURCE</button></div>`;
  }
  if(trace.loading){
    return `<div class="circulation-trace compact loading"><div class="search-spinner"></div><div><span class="circulation-kicker">TRACING PUBLIC SOURCES</span><p>Reading the fact-check page for cited posts, videos, and public links…</p></div></div>`;
  }
  if(trace.error){
    return `<div class="circulation-trace unavailable"><span class="circulation-kicker">SOURCE TRACE UNAVAILABLE</span><p>${esc(trace.error)}</p><button class="trace-source-btn" type="button" onclick="loadRumourOrigins(decodeURIComponent('${encodedId}'),true)">TRY AGAIN</button></div>`;
  }
  const result=trace.data||{};
  const sources=result.cited_sources||[];
  const earliest=result.earliest_public_copy;
  const earliestIndex=earliest?Math.max(0,sources.findIndex(source=>source.url===earliest.url)):0;
  return `<div class="circulation-trace expanded ${sources.length?'found':'unavailable'}">
    <div class="circulation-trace-head"><div><span class="circulation-kicker">CIRCULATING CLAIM</span><h4>${esc(result.claim_text||item.headline||'Reviewed claim')}</h4></div><span class="trace-status ${sources.length?'found':'unknown'}">${sources.length?`${sources.length} PUBLIC SOURCE${sources.length!==1?'S':''} CITED`:'ORIGIN NOT PUBLICLY TRACEABLE'}</span></div>
    ${earliest?`<div class="earliest-source"><span>EARLIEST PUBLIC COPY TRUTHSCAN COULD TIMESTAMP</span>${rumourOriginSourceHTML(earliest,{earliest:true,articleId:id,index:earliestIndex})}</div>`:''}
    ${sources.length?`<div class="cited-source-list"><span>PUBLIC POSTS, VIDEOS OR PAGES CITED BY ${esc(result.review_publisher||item.source||'THE FACT-CHECKER')}</span>${sources.map((source,index)=>rumourOriginSourceHTML(source,{articleId:id,index})).join('')}</div>`:`<div class="origin-unknown"><b>No safe public origin link was found.</b><p>The checked rumour remains visible, but TRUTHSCAN will not guess who created or first uploaded it.</p></div>`}
    <p class="circulation-note">${esc(result.note||'Cited copies are not proof of the first uploader or creator.')}</p>
  </div>`;
}

async function loadRumourOrigins(articleId,force=false){
  const id=String(articleId||'');
  if(!id||(!force&&state.rumourOrigins[id]?.loading))return;
  state.rumourOrigins={...state.rumourOrigins,[id]:{loading:true,error:'',data:null}};
  if(['home','rumours','article'].includes(state.page))render();
  try{
    const response=await fetch(`/api/v1/rumours/${encodeURIComponent(id)}/origins`);
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(payload.detail||'Could not trace this rumour’s public circulation source.');
    state.rumourOrigins={...state.rumourOrigins,[id]:{loading:false,error:'',data:payload}};
  }catch(error){
    state.rumourOrigins={...state.rumourOrigins,[id]:{loading:false,error:error.message||'Public-source tracing is temporarily unavailable.',data:null}};
  }
  if(['home','rumours','article'].includes(state.page))render();
}
window.loadRumourOrigins=loadRumourOrigins;

function openRumourSource(articleId,index=0,earliest=false){
  const id=String(articleId||'');
  const result=state.rumourOrigins[id]?.data;
  if(!result){toast('Trace this rumour’s public sources first.');return;}
  const sources=result.cited_sources||[];
  const source=earliest?result.earliest_public_copy:sources[index];
  if(!source){toast('This circulation source is no longer available in the trace.');return;}
  state.rumourSource={
    articleId:id,
    sourceIndex:index,
    source,
    trace:result,
    isEarliest:Boolean(earliest||result.earliest_public_copy?.url===source.url),
    returnPage:state.page,
    returnArticleId:state._articleId||'',
  };
  navigate('rumour-source');
}
window.openRumourSource=openRumourSource;

function backFromRumourSource(){
  const previous=state.rumourSource;
  if(previous?.returnPage==='article'&&previous.returnArticleId){
    navigate('article',{id:previous.returnArticleId});
    return;
  }
  navigate('rumours');
}
window.backFromRumourSource=backFromRumourSource;

async function copyRumourSourceLink(){
  const url=state.rumourSource?.source?.url||'';
  if(!url)return;
  try{
    await navigator.clipboard.writeText(url);
    toast('Public source link copied');
  }catch(_){
    window.prompt('Copy this public source link:',url);
  }
}
window.copyRumourSourceLink=copyRumourSourceLink;

function renderRumourSource(){
  const selected=state.rumourSource;
  if(!selected?.source){
    return `<div class="page wrap"><div class="glass empty" style="margin-top:42px"><div class="big">↗</div><h3>Circulation source unavailable</h3><p>Return to Rumours and trace a public source again.</p><button class="btn btn-primary" onclick="navigate('rumours')">Back to Rumours</button></div>${footer()}</div>`;
  }
  const source=selected.source;
  const trace=selected.trace||{};
  const url=/^https?:\/\//i.test(source.url||'')?source.url:'';
  const reviewUrl=/^https?:\/\//i.test(trace.review_url||'')?trace.review_url:'';
  let host='Public source';
  try{host=new URL(url).hostname.replace(/^www\./,'')||host;}catch(_){}
  const sourceKind={social_post:'Public social-media post',video:'Public video',public_page:'Public website or archived copy'}[source.source_kind]||'Public circulation source';
  return `<div class="page wrap rumour-source-page">
    <div class="backbar"><button class="btn btn-sm btn-ghost" onclick="backFromRumourSource()">← Back to ${selected.returnPage==='article'?'Fact-check Review':'Rumours'}</button><span class="demo-pill"><span class="pulse"></span>CIRCULATION SOURCE RECORD</span></div>
    <section class="glass source-record-head">
      <div class="source-record-icon">↗</div>
      <div><div class="result-kicker">${selected.isEarliest?'EARLIEST TIMESTAMPED COPY FOUND':'FACT-CHECKER-CITED PUBLIC SOURCE'}</div><span class="circulation-platform">${esc(source.platform||host)}</span><h1>${esc(source.title||'Public source carrying the reviewed claim')}</h1><p>${esc(source.citation_context||'This source was linked from the attributed fact-check review.')}</p></div>
    </section>
    <div class="source-record-grid">
      <section class="glass panel source-record-details"><div class="result-kicker">SOURCE DETAILS</div><dl>
        <div><dt>Platform or publisher</dt><dd>${esc(source.platform||host)}</dd></div>
        ${source.account?`<div><dt>Account</dt><dd>${esc(source.account)}</dd></div>`:''}
        <div><dt>Source type</dt><dd>${esc(sourceKind)}</dd></div>
        <div><dt>Public timestamp</dt><dd>${esc(rumourSourceDate(source.published_at))}</dd></div>
        <div><dt>Host</dt><dd>${esc(host)}</dd></div>
        <div><dt>Identified through</dt><dd>${esc(trace.review_publisher||'Attributed fact-check review')}</dd></div>
      </dl></section>
      <aside class="glass panel source-claim-panel"><div class="result-kicker">CLAIM THAT WAS REVIEWED</div><h2>${esc(trace.claim_text||'Reviewed circulating claim')}</h2><p>This source is presented as a cited circulation record. It is not automatically the creator or first uploader of the claim.</p></aside>
    </div>
    <section class="glass source-link-actions"><div><div class="result-kicker">PUBLIC SOURCE LINK</div><h2>Open the cited post or page</h2><p>Some platforms require sign-in, restrict regions, or remove content after a fact-check is published. The in-app source record above remains available even when the external platform refuses access.</p></div><div class="source-action-buttons">${url?`<a class="btn btn-primary" href="${esc(url)}" target="_blank" rel="noopener noreferrer">OPEN PUBLIC SOURCE ↗</a>`:''}<button class="btn" type="button" onclick="copyRumourSourceLink()">COPY LINK</button></div></section>
    <div class="method-disclosure"><div class="method-disclosure-mark">i</div><div><b>SOURCE-TRACE SCOPE</b><p>${esc(trace.note||'This link was cited by the fact-checker and is not proof of the first uploader.')}</p></div></div>
    <div class="verify-again"><button class="btn" onclick="openRumourReview('${esc(selected.articleId)}')">VIEW REVIEW IN TRUTHSCAN</button>${reviewUrl?`<a class="btn" href="${esc(reviewUrl)}" target="_blank" rel="noopener noreferrer">OPEN ${esc(trace.review_publisher||'PUBLISHER').toUpperCase()} REVIEW ↗</a>`:''}<button class="btn btn-primary" onclick="verifySubmittedText(decodeURIComponent('${encodeURIComponent(trace.claim_text||'').replace(/'/g,'%27')}'))">VERIFY THIS CLAIM AGAIN</button></div>
    ${footer()}
  </div>`;
}

function rumourCard(item){
  const finding=rumourFinding(item);
  const status=feedVerdictMeta(item);
  const published=item.published_at?timeAgo(item.published_at):'Recently reviewed';
  const encodedId=encodeURIComponent(item.id||'').replace(/'/g,'%27');
  const hasExplicitNegativeFinding=finding.cls==='rumour-false'||finding.cls==='rumour-context';
  const tracedReviewUrl=state.rumourOrigins[String(item.id||'')]?.data?.review_url;
  const publisherUrl=/^https?:\/\//i.test(tracedReviewUrl||item.url||'')?(tracedReviewUrl||item.url):'';
  return `<article class="glass rumour-card ${finding.cls} ${status.cls}">
    <div class="rumour-card-top"><span class="rumour-status">${status.icon} ${status.label}</span>${publisherUrl?`<a class="rumour-publisher-link" href="${esc(publisherUrl)}" target="_blank" rel="noopener noreferrer" aria-label="Open ${esc(item.source)} fact-check review">${esc(item.source)} ↗</a>`:`<button type="button" class="rumour-publisher-link" onclick="openRumourReview(decodeURIComponent('${encodedId}'))" aria-label="View ${esc(item.source)} fact-check review">${esc(item.source)} →</button>`}</div>
    <h3>${esc(item.headline)}</h3>
    <p>${esc(item.description||'Open the publisher’s review for the examined claim, evidence, and conclusion.')}</p>
    <div class="feed-verdict-reason">${esc(status.reason)}</div>
    ${hasExplicitNegativeFinding?`<div class="external-review-note"><b>Negative finding published by ${esc(item.fact_check_attribution?.publisher||item.source)}</b><span>Published ${esc(published)} · This conclusion belongs to the named publisher; TRUTHSCAN did not conduct field reporting.</span></div>`:''}
    ${rumourOriginHTML(item)}
    <div class="rumour-meta"><span>${esc(published)}</span><span>Latest 14-day review window</span></div>
    <div class="rumour-actions"><button class="btn btn-sm" type="button" onclick="openRumourReview(decodeURIComponent('${encodedId}'))">⚖ READ FACT CHECK</button><button class="btn btn-sm btn-primary" onclick="verifyRumourReview(decodeURIComponent('${encodedId}'))">VIEW IN-APP REVIEW EVIDENCE</button></div>
  </article>`;
}

async function loadRumours({force=false}={}){
  state.rumours.loading=true;
  state.rumours.refreshing=force;
  if(state.page==='rumours')render();
  try{
    let refreshStats=null;
    if(force){
      const refreshed=await fetch('/api/v1/rumours/refresh',{method:'POST'});
      if(!refreshed.ok)throw new Error(`Refresh service returned ${refreshed.status}`);
      refreshStats=await refreshed.json();
    }
    const response=await fetch('/api/v1/rumours?limit=60');
    if(!response.ok)throw new Error(`Rumour feed returned ${response.status}`);
    const payload=await response.json();
    state.rumours={
      loading:false,refreshing:false,items:payload.articles||[],error:'',
      warnings:payload.meta?.warnings||[],refreshedAt:payload.meta?.refreshed_at||new Date().toISOString(),
      recencyDays:payload.meta?.recency_days||14,lastRefresh:refreshStats,
    };
    if(force){
      const fresh=refreshStats?.new_items||0;
      toast(fresh?`${fresh} new fact-check review${fresh!==1?'s':''} added`:`No new publisher reviews yet · ${refreshStats?.updated_items||0} existing items refreshed`);
    }
  }catch(error){
    state.rumours={...state.rumours,loading:false,refreshing:false,error:error.message||'Fact-check feeds are temporarily unavailable.'};
    if(force)toast('Some fact-check feeds could not be refreshed');
  }
  if(['home','rumours'].includes(state.page))render();
}
window.loadRumours=loadRumours;
window.refreshRumours=()=>loadRumours({force:true});

function redditPostById(id){
  return state.reddit.items.find(item=>String(item.id)===String(id));
}

async function loadRedditFeed({group=state.reddit.group,force=false}={}){
  const selected=['All','Verification','India','World'].includes(group)?group:'All';
  state.reddit={...state.reddit,group:selected,loading:true,refreshing:force,error:''};
  if(state.page==='reddit')render();
  try{
    const params=new URLSearchParams({limit:'60'});
    if(selected!=='All')params.set('group',selected);
    if(force)params.set('refresh','true');
    const response=await fetch(`/api/v1/reddit/posts?${params}`);
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(payload.detail||`Reddit feed returned ${response.status}`);
    state.reddit={
      ...state.reddit,
      loading:false,
      refreshing:false,
      items:payload.posts||[],
      mode:payload.mode||'',
      error:'',
      warnings:payload.warnings||[],
      refreshedAt:payload.refreshed_at||new Date().toISOString(),
    };
    if(force)toast(`Reddit feed refreshed · ${state.reddit.items.length} current post${state.reddit.items.length!==1?'s':''}`);
  }catch(error){
    state.reddit={...state.reddit,loading:false,refreshing:false,error:error.message||'The current Reddit feed is temporarily unavailable.'};
    if(force)toast('The Reddit feed could not be refreshed');
  }
  if(state.page==='reddit')render();
}
window.loadRedditFeed=loadRedditFeed;
window.refreshRedditFeed=()=>loadRedditFeed({group:state.reddit.group,force:true});

function setRedditGroup(group){
  if(!['All','Verification','India','World'].includes(group))return;
  loadRedditFeed({group});
}
window.setRedditGroup=setRedditGroup;

function redditSourceLabel(item){
  return item.direct_reddit_post?'DIRECT REDDIT POST':'GOOGLE-INDEXED REDDIT DISCOVERY';
}

function redditCommunityLabel(item){
  const value=String(item.subreddit||'').replace(/^r\//i,'').trim();
  return !value||['unknown','reddit'].includes(value.toLowerCase())?'Subreddit unavailable':`r/${value}`;
}

function redditCardHTML(item){
  const id=encodeURIComponent(String(item.id||'')).replace(/'/g,'%27');
  const excerpt=String(item.body||'').trim();
  const thumbnail=/^https:\/\//i.test(item.thumbnail_url||'')?item.thumbnail_url:'';
  const score=item.direct_reddit_post?`▲ ${Number(item.score||0).toLocaleString('en-IN')} · ${Number(item.comment_count||0).toLocaleString('en-IN')} comments`:'Public vote and comment counts unavailable in indexed fallback';
  return `<article class="glass reddit-card reddit-${esc(String(item.group||'world').toLowerCase())}">
    ${thumbnail?`<button class="reddit-thumb" type="button" onclick="openRedditPost(decodeURIComponent('${id}'))"><img src="${esc(thumbnail)}" loading="lazy" decoding="async" alt=""></button>`:`<button class="reddit-thumb reddit-text-thumb" type="button" onclick="openRedditPost(decodeURIComponent('${id}'))"><span>r/</span><b>${esc(redditCommunityLabel(item).replace(/^r\//,''))}</b></button>`}
    <div class="reddit-card-body">
      <div class="reddit-card-labels"><span class="reddit-group">${esc(item.group||'World')}</span><span class="reddit-source ${item.direct_reddit_post?'direct':'indexed'}">${redditSourceLabel(item)}</span></div>
      <button class="reddit-title-button" type="button" onclick="openRedditPost(decodeURIComponent('${id}'))"><h3>${esc(item.title||'Reddit post')}</h3></button>
      ${excerpt?`<p>${esc(excerpt.slice(0,260))}${excerpt.length>260?'…':''}</p>`:''}
      <div class="reddit-meta"><span>${esc(redditCommunityLabel(item))}</span>${item.author?`<span>u/${esc(item.author)}</span>`:''}<span>${esc(timeAgo(item.created_at))}</span></div>
      <div class="reddit-engagement">${esc(score)}</div>
      ${!item.direct_reddit_post?'<div class="reddit-index-note">Direct Reddit permalink could not be recovered. This card shows a current Google-indexed Reddit record, not a complete subreddit listing.</div>':''}
      <div class="reddit-card-actions"><button class="btn btn-sm" type="button" onclick="openRedditPost(decodeURIComponent('${id}'))">VIEW POST</button><button class="btn btn-sm btn-primary" type="button" onclick="verifyRedditPost(decodeURIComponent('${id}'))">🔎 COMPARE & VERIFY</button></div>
    </div>
  </article>`;
}

function renderReddit(){
  const items=state.reddit.items;
  const mode=state.reddit.mode==='Reddit OAuth API'?'Official Reddit OAuth · direct new-post listings':'Current Google-indexed Reddit discovery fallback';
  const refreshed=state.reddit.refreshedAt?new Date(state.reddit.refreshedAt).toLocaleString('en-IN'):'Waiting for first update';
  return `<div class="page wrap reddit-page">
    <div class="reddit-masthead">
      <div><div class="result-kicker">CURRENT PUBLIC REDDIT POSTS</div><h1>Reddit Claim & News Desk</h1><p>Browse current posts from verification communities and India/world news. Posts are not fact-checked automatically—choose Verify only when you want TRUTHSCAN to compare a post’s claim or media with external evidence.</p></div>
      <button class="btn btn-primary" onclick="refreshRedditFeed()" ${state.reddit.refreshing?'disabled':''}>${state.reddit.refreshing?'REFRESHING…':'↻ REFRESH POSTS'}</button>
    </div>
    <div class="reddit-disclosure"><b>Feed mode:</b> ${esc(mode)}. ${state.reddit.mode==='Reddit OAuth API'?'Configured app-only access retrieves public /new listings directly from Reddit.':'Reddit blocks anonymous listings in this environment, so TRUTHSCAN honestly shows Reddit pages currently indexed by Google News. This fallback may be incomplete or delayed and is labelled on every card.'}</div>
    <div class="reddit-toolbar"><div class="filters" role="group" aria-label="Reddit feed filters">${['All','Verification','India','World'].map(group=>`<button class="chip ${state.reddit.group===group?'active':''}" onclick="setRedditGroup('${group}')">${group}</button>`).join('')}</div><span>Updated ${esc(refreshed)}</span></div>
    ${state.reddit.error?`<div class="feed-alert">${esc(state.reddit.error)}</div>`:''}
    ${state.reddit.loading&&!items.length?`<div class="glass search-pending"><div class="search-spinner"></div><div><h3>Loading current Reddit posts…</h3><p>Checking r/IsItBullshit, r/DebunkThis, r/factcheck, r/india, r/IndiaNews, r/news and r/worldnews.</p></div></div>`:items.length?`<div class="reddit-grid">${items.map(redditCardHTML).join('')}</div>`:`<div class="glass empty"><div class="big">r/</div><h3>No current indexed posts were returned</h3><p>Try Refresh Posts or select another feed group. An empty discovery response is not a statement about activity on Reddit.</p></div>`}
    ${state.reddit.warnings.length?`<details class="glass feed-warnings"><summary>Feed notes (${state.reddit.warnings.length})</summary><ul>${state.reddit.warnings.map(note=>`<li>${esc(note)}</li>`).join('')}</ul></details>`:''}
    ${footer()}
  </div>`;
}

function openRedditPost(id){
  const item=redditPostById(id);
  if(!item){toast('This post is no longer in the current feed. Refresh and try again.');return;}
  state.reddit.selectedId=String(id);
  navigate('reddit-post');
}
window.openRedditPost=openRedditPost;

function renderRedditPost(){
  const item=redditPostById(state.reddit.selectedId);
  if(!item)return renderReddit();
  const direct=Boolean(item.direct_reddit_post);
  const media=/^https:\/\//i.test(item.media_url||'')?item.media_url:'';
  const thumbnail=/^https:\/\//i.test(item.thumbnail_url||'')?item.thumbnail_url:'';
  const sourceUrl=/^https:\/\//i.test(item.permalink||'')?item.permalink:'';
  return `<div class="page wrap reddit-detail-page">
    <div class="backbar"><button class="btn btn-sm btn-ghost" onclick="navigate('reddit')">← Back to Reddit feed</button><span class="reddit-source ${direct?'direct':'indexed'}">${redditSourceLabel(item)}</span></div>
    <article class="glass reddit-post-detail">
      <div class="reddit-post-heading"><div><div class="reddit-community">${esc(redditCommunityLabel(item))} · ${esc(item.group||'World')}</div><h1>${esc(item.title||'Reddit post')}</h1><div class="reddit-meta"><span>${item.author?`u/${esc(item.author)} · `:''}${esc(timeAgo(item.created_at))}</span>${direct?`<span>▲ ${Number(item.score||0).toLocaleString('en-IN')} · ${Number(item.comment_count||0).toLocaleString('en-IN')} comments</span>`:''}</div></div></div>
      ${item.body?`<div class="reddit-post-body">${esc(item.body)}</div>`:''}
      ${item.media_kind==='image'&&(media||thumbnail)?`<img class="reddit-detail-image" src="${esc(media||thumbnail)}" alt="Attached Reddit post image" loading="lazy">`:item.media_kind==='video'&&media?`<a class="reddit-media-link" href="${esc(media)}" target="_blank" rel="noopener noreferrer">OPEN REDDIT VIDEO MEDIA ↗</a>`:thumbnail?`<img class="reddit-detail-image compact" src="${esc(thumbnail)}" alt="Reddit post thumbnail" loading="lazy">`:''}
      ${!direct?'<div class="reddit-index-note prominent"><b>Direct post link unavailable</b><span>This is the title and metadata of a current Reddit result discovered through Google News indexing. TRUTHSCAN could not safely recover the direct Reddit permalink, body, votes, comments, or attached media.</span></div>':''}
      <div class="reddit-detail-actions">${sourceUrl?`<a class="btn" href="${esc(sourceUrl)}" target="_blank" rel="noopener noreferrer">${direct?'OPEN ON REDDIT':'OPEN INDEXED RESULT'} ↗</a>`:''}<button class="btn btn-primary" onclick="verifyRedditPost(decodeURIComponent('${encodeURIComponent(String(item.id||'')).replace(/'/g,'%27')}'))">🔎 COMPARE WITH FACT-CHECK SOURCES</button></div>
    </article>
    <div class="method-disclosure"><div class="method-disclosure-mark">i</div><div><b>USER-TRIGGERED NEWS-TO-FACT-CHECK COMPARISON</b><p>No comparison ran when this post was fetched or opened. Compare & Verify extracts the main claim, searches TRUTHSCAN’s connected fact-check sources and current publisher coverage, and keeps every finding attributed to its named source. A direct Reddit URL uses the public-post/media workflow when available; an indexed-only record is checked from its visible title and body without claiming unavailable media was analyzed.</p></div></div>
    ${footer()}
  </div>`;
}

function verifyRedditPost(id){
  const item=redditPostById(id);
  if(!item){toast('This post is no longer in the current feed.');return;}
  if(item.direct_reddit_post&&/^https:\/\//i.test(item.permalink||'')){
    runVerificationJob(item.permalink,`Reddit post · ${redditCommunityLabel(item)} · comparing with fact-check sources`,'link');
    return;
  }
  const visibleClaim=[item.title,item.body].filter(Boolean).join('\n').trim();
  if(visibleClaim.length<3){toast('This indexed record does not expose enough text to verify.');return;}
  runVerificationJob(visibleClaim,`Google-indexed Reddit title · ${redditCommunityLabel(item)} · comparing with fact-check sources`,'text');
}
window.verifyRedditPost=verifyRedditPost;

function ensureRumourArticle(backendId){
  const articleId=`live_${backendId}`;
  let article=getArticle(articleId);
  if(article)return article;
  const item=state.rumours.items.find(review=>String(review.id)===String(backendId));
  if(!item)return null;
  article=liveToArticle(item,0);
  ARTICLES.unshift(article);
  return article;
}

function openRumourReview(backendId){
  const article=ensureRumourArticle(backendId);
  if(!article){toast('This fact-check review is no longer in the current feed. Refresh and try again.');return;}
  state._articleId=article.id;
  navigate('article',{id:article.id});
}
window.openRumourReview=openRumourReview;

function verifyRumourReview(backendId){
  const article=ensureRumourArticle(backendId);
  if(!article){toast('This fact-check review is no longer in the current feed. Refresh and try again.');return;}
  verifyArticle(article.id);
}
window.verifyRumourReview=verifyRumourReview;

async function refreshEverything(){
  state.live.loading=true;
  state.rumours.refreshing=true;
  state.reddit.refreshing=true;
  render();
  toast('Refreshing live news, fact checks, and Reddit posts…');
  try{
    const response=await fetch('/api/v1/news/refresh',{method:'POST'});
    if(!response.ok)throw new Error(`Refresh service returned ${response.status}`);
    const stats=await response.json();
    await Promise.all([loadLiveNews(),loadRumours({force:true}),loadRedditFeed({group:state.reddit.group,force:true})]);
    const fresh=stats.new_items||0;
    toast(fresh?`${fresh} new news item${fresh!==1?'s':''} added · existing reports refreshed`:`No newly published news yet · ${stats.updated_items||0} existing reports refreshed`);
  }catch(error){
    state.live.loading=false;
    state.rumours.refreshing=false;
    state.reddit.refreshing=false;
    toast('Refresh completed with source warnings');
    await Promise.all([loadLiveNews(),loadRumours(),loadRedditFeed({group:state.reddit.group})]);
  }
}
window.refreshEverything=refreshEverything;

/* ---------- helpers ---------- */
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

function toast(msg){
  let t=$('#toast'); t.innerHTML='✨ '+msg; t.classList.add('show');
  clearTimeout(t._t); t._t=setTimeout(()=>t.classList.remove('show'),2600);
}

function truthscanMark(){
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2 4 5v6c0 5 3.5 8 8 11 4.5-3 8-6 8-11V5l-8-3z"/><path d="m9 12 2 2 4-4"/></svg>`;
}

function accountInitials(name){
  const parts=String(name||'User').trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.charAt(0)||'U')+(parts.length>1?(parts.at(-1)?.charAt(0)||''):'')).toUpperCase();
}

function updateNavUser(){
  const avatar=$('#userAvatar');
  const button=$('#accountButton');
  if(!avatar||!button)return;
  if(state.user){
    avatar.textContent=accountInitials(state.user.name);
    avatar.classList.remove('brand-avatar');
    avatar.classList.add('user-avatar');
  }else{
    avatar.innerHTML=truthscanMark();
    avatar.classList.remove('user-avatar');
    avatar.classList.add('brand-avatar');
  }
  const label=state.user?`Account for ${state.user.name}`:'Create account or sign in';
  button.title=label;
  button.setAttribute('aria-label',label);
}

async function loadSession(){
  try{
    const response=await fetch('/api/v1/auth/me');
    state.user=response.ok?await response.json():null;
  }catch(_){state.user=null;}
  updateNavUser();
  if(state.page==='signup')render();
}

async function loadSystemHealth(){
  try{
    const response=await fetch('/api/v1/health');
    if(!response.ok)throw new Error(`Health ${response.status}`);
    const payload=await response.json();
    state.system={
      ocrAvailable:Boolean(payload.ocr_available),
      ocrLanguages:Array.isArray(payload.ocr_languages)?payload.ocr_languages:[],
      checked:true,
    };
  }catch(_){state.system={ocrAvailable:false,ocrLanguages:[],checked:true};}
  if(['home','search','analyze'].includes(state.page))render();
}

async function loadAuthProviders(){
  try{
    const response=await fetch('/api/v1/auth/providers');
    if(!response.ok)return;
    const payload=await response.json();
    state.auth.providers={
      checked:true,
      password:payload.password_login?.enabled!==false,
      google:Boolean(payload.google?.enabled),
      meta:Boolean(payload.meta?.enabled),
      email:Boolean(payload.email_delivery?.enabled),
      development:Boolean(payload.development_links),
      productionReady:Boolean(payload.production_ready),
    };
    if(state.page==='signup')render();
  }catch(_){}
}

async function handleAuthReturn(){
  const params=new URLSearchParams(location.search);
  const verifyToken=params.get('verify_email');
  const resetToken=params.get('reset_password');
  const oauthSuccess=params.get('auth')==='success';
  const oauthError=params.get('auth_error');
  if(!(verifyToken||resetToken||oauthSuccess||oauthError))return;
  history.replaceState({},'',location.pathname+location.hash);
  state.page='signup';
  if(resetToken){
    state.auth={...state.auth,mode:'reset',resetToken,error:'',message:'Choose a new password for your account.',actionUrl:''};
    render();
    return;
  }
  if(verifyToken){
    state.auth={...state.auth,loading:true,error:'',message:'Verifying your email…',actionUrl:''};render();
    try{
      const response=await fetch('/api/v1/auth/verify-email',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:verifyToken})});
      const payload=await response.json().catch(()=>({}));
      if(!response.ok)throw new Error(authError(payload,'The verification link is invalid or expired.'));
      state.user=payload.user;
      state.auth={...state.auth,loading:false,error:'',message:payload.message||'Email verified successfully.'};
      updateNavUser();
    }catch(error){state.auth={...state.auth,loading:false,error:error.message,message:''};}
    render();
    return;
  }
  if(oauthSuccess){
    await loadSession();
    state.auth={...state.auth,loading:false,error:'',message:'Social sign-in completed successfully.'};
  }else{
    const messages={oauth_state:'The social sign-in state check failed. Please try again.',oauth_expired:'The social sign-in request expired. Please try again.',oauth_failed:'The provider could not complete sign-in.'};
    state.auth={...state.auth,loading:false,error:messages[oauthError]||'Social sign-in could not be completed.',message:''};
  }
  render();
}

/* ---------- navigation ---------- */
function navigate(page, opts={}){
  state.page = page;
  if(opts.search){
    state.search={...state.search,...opts.search};
    if(Object.prototype.hasOwnProperty.call(opts.search,'q')&&!Object.prototype.hasOwnProperty.call(opts.search,'draft')){
      state.search.draft=String(opts.search.q??'');
    }
  }
  window.scrollTo({top:0,behavior:'smooth'});
  $('#navlinks').classList.remove('open');
  const menuButton=$('.hamburger');if(menuButton)menuButton.setAttribute('aria-expanded','false');
  render(opts);
  // Keep Analyze highlighted throughout the verification workflow.
  const activePage=page.startsWith('verify-')?'analyze':page==='reddit-post'?'reddit':page;
  $$('.nav-links button').forEach(b=>b.classList.toggle('active', b.dataset.nav===activePage));
}
window.navigate = navigate;

/* ---------- news card ---------- */
function imageUploadButton(context, label='UPLOAD NEWS SCREENSHOT'){
  return `<button class="btn" onclick="document.getElementById('imageUpload-${context}').click()">▣ ${label}</button>
    <input class="hidden" id="imageUpload-${context}" type="file" accept="image/png,image/jpeg,image/webp,image/tiff,image/bmp" onchange="verifyImageInput(this)">`;
}

function videoUploadButton(context, label='CHOOSE VIDEO'){
  return `<button class="btn" onclick="document.getElementById('videoUpload-${context}').click()">▶ ${label}</button>
    <input class="hidden" id="videoUpload-${context}" type="file" accept="video/mp4,video/webm,video/quicktime,video/x-matroska,video/mpeg,.mp4,.webm,.mov,.mkv,.mpeg,.mpg" onchange="verifyVideoInput(this)">`;
}

function newsImageAttrs(a){
  const fallback=a.fallbackImage||a.image;
  return `data-fallback="${esc(fallback)}" loading="lazy" decoding="async" onload="newsImageCheck(this)" onerror="newsImageFallback(this)"`;
}

function cardHTML(a){
  const badge=a.isLive?'LIVE FEED':'DEMO DATA';
  const status=feedVerdictMeta(a);
  const analyze=`<button class="btn btn-sm btn-primary" onclick="verifyArticle('${a.id}')">🔎 ${status.verdict==='MORE VERIFICATION NEEDED'?'VERIFY MORE IN TRUTHSCAN':'VIEW IN-APP EVIDENCE'}</button>`;
  return `<article class="glass card ${status.cls}" onclick="openArticle('${a.id}')">
    <div class="thumb">
      <span class="cat">${esc(a.category)}</span>
      ${a.trending?'<span class="fire">🔥 TRENDING</span>':''}
      <span class="demo-tag">${badge}</span>
      <img src="${esc(a.image)}" ${newsImageAttrs(a)} alt="">
    </div>
    <div class="body">
      <h3>${esc(a.headline)}</h3>
      ${feedVerdictBadge(a)}
      <p class="desc">${esc(a.description)}</p>
      <div class="meta">
        <span>${esc(a.source)}</span><span class="dot"></span><span>${esc(a.time)}</span>
      </div>
      <div class="actions" onclick="event.stopPropagation()">
        <button class="btn btn-sm" onclick="openArticle('${a.id}')">📖 View Details</button>
        ${analyze}
      </div>
    </div>
  </article>`;
}

/* =====================================================================
   PAGES
   ===================================================================== */
function renderHome(){
  const trending = ARTICLES.filter(a=>a.trending).slice(0,6);
  const six = trending.length>=6?trending:[...trending,...ARTICLES.filter(a=>!a.trending)].slice(0,6);
  const indiaLive=pickDiverse(ARTICLES.filter(a=>a.isLive&&a.category==='India'),6);
  const recentRumours=state.rumours.items.slice(0,4);
  return `<div class="page">
    <section class="hero wrap">
      <div class="center">
        <div class="eyebrow"><span class="demo-pill"><span class="pulse"></span>${state.live.connected?'LIVE NEWS CONNECTED':'CONNECTING LIVE NEWS'} · EVIDENCE CHECKS</span></div>
        <h1>What's Trending.<br><span class="grad">What's True?</span></h1>
        <p class="lead">Search live reporting or upload a news screenshot to compare its claim against independent coverage.</p>
        <div class="searchbar">
          <span class="mag">🔍</span>
          <input id="homeSearch" value="${esc(state.search.draft||'')}" placeholder="Search AI, technology, sports, politics, science..." autocomplete="off" />
          <button class="btn btn-primary" onclick="doHomeSearch()">SEARCH</button>
        </div>
        <div class="hero-actions">
          ${imageUploadButton('home','VERIFY SCREENSHOT')}
          <button class="btn" onclick="navigate('trending')">🔥 Explore Trending</button>
          <button class="btn" onclick="navigate('reddit')">r/ Browse Reddit</button>
          <button class="btn" onclick="refreshEverything()">↻ Refresh Everything</button>
          <button class="btn btn-primary" onclick="navigate('analyze')">🔎 Verify News</button>
        </div>
        <div class="stats">
          <div class="stat reveal"><b>${ARTICLES.filter(a=>a.isLive).length}</b><span>Live headlines loaded</span></div>
          <div class="stat reveal" style="animation-delay:.08s"><b>${state.live.connected?'Online':'Fallback'}</b><span>Feed service status</span></div>
          <div class="stat reveal" style="animation-delay:.16s"><b>Hybrid</b><span>Google + publisher RSS</span></div>
          <div class="stat reveal" style="animation-delay:.24s"><b>Evidence</b><span>Cross-source verification</span></div>
        </div>
      </div>
    </section>

    <div class="spacer"></div>

    <section class="wrap">
      <div class="section-head">
        <h2>🔥 Top Trending News</h2>
        <span class="sub">${state.live.loading?'Updating feeds…':state.live.connected?'Live aggregated headlines':'Demo fallback'}</span>
      </div>
      ${state.live.warning?`<p style="color:var(--muted);font-size:12px;margin:-8px 0 14px">Feed note: ${esc(state.live.warning)}</p>`:''}
      <div class="cards">${six.map(cardHTML).join('')}</div>
    </section>

    ${indiaLive.length?`<div class="spacer"></div><section class="wrap"><div class="section-head"><h2>🇮🇳 India Live</h2><span class="sub">Multi-publisher coverage</span></div><div class="source-strip"><b>CONNECTED:</b><span>Aaj Tak</span><span>Zee News</span><span>NDTV</span><span>India Today</span><span>ABP</span><span>News18</span><span>TOI</span><span>The Hindu</span><span>Times Now</span><span>TV9</span><span>+ regional sources</span></div><div class="cards">${indiaLive.map(cardHTML).join('')}</div><div style="text-align:right;margin-top:14px"><button class="btn btn-sm" onclick="navigate('search',{search:{q:'',cat:'India',sort:'Newest'}})">View all India coverage →</button></div></section>`:''}

    <div class="spacer"></div>

    <section class="wrap rumour-home-section">
      <div class="section-head"><div><h2>⚠ Latest Rumours & Fact Checks</h2><p class="section-deck">Reviews published in the latest ${state.rumours.recencyDays||14} days only.</p></div><div class="section-actions"><button class="btn btn-sm" onclick="refreshRumours()" ${state.rumours.refreshing?'disabled':''}>${state.rumours.refreshing?'Refreshing…':'↻ Refresh'}</button><button class="btn btn-sm btn-primary" onclick="navigate('rumours')">View all reviews →</button></div></div>
      ${state.rumours.error?`<div class="feed-alert">${esc(state.rumours.error)}</div>`:''}
      ${recentRumours.length?`<div class="rumour-grid compact">${recentRumours.map(rumourCard).join('')}</div>`:`<div class="glass search-pending"><div class="search-spinner"></div><div><h3>Loading recent fact checks…</h3><p>Connecting to India-focused misinformation review feeds.</p></div></div>`}
    </section>

    <div class="spacer"></div>

    <section class="wrap">
      <div class="section-head"><h2># Trending Topics</h2><span class="sub">Tap to search</span></div>
      <div class="topics">
        ${TRENDING_TOPICS.map(t=>`<button class="chip" onclick="topicSearch('${t}')">${esc(t)}</button>`).join('')}
      </div>
    </section>

    <div class="spacer"></div>

    <section class="wrap">
      <div class="section-head"><h2>⚙️ How It Works</h2><span class="sub">Explainable by design</span></div>
      <div class="how">
        ${[
          ['1','Search','Find a news article.'],
          ['2','Read','Open the article.'],
          ['3','Analyze','AI examines the content.'],
          ['4','Check Claims','Important claims are identified.'],
          ['5','Understand','Get an explainable report.'],
        ].map(([n,t,d],i)=>`<div class="step">
          <div class="num">${n}</div><h4>${t}</h4><p>${d}</p>
          ${i<4?'<div class="arrow">→</div>':''}
        </div>`).join('')}
      </div>
    </section>
    ${footer()}
  </div>`;
}

function renderTrending(){
  return `<div class="page wrap">
    <div class="section-head" style="margin-top:34px">
      <h2>🔥 Trending News</h2><div class="section-actions"><span class="sub">${state.live.loading?'Refreshing…':state.live.connected?'Live feeds + labeled demos':'Demo fallback'}</span><button class="btn btn-sm" onclick="refreshEverything()">↻ Refresh Everything</button></div>
    </div>
    <p style="color:var(--muted);margin:-8px 0 22px;max-width:700px">Current headlines are aggregated from Google News discovery and direct publisher feeds. Open a live item to continue to the original publisher.</p>
    <div class="cards">${[...ARTICLES].sort((a,b)=>(Number(Boolean(b.isLive))-Number(Boolean(a.isLive)))||(Number(Boolean(b.trending))-Number(Boolean(a.trending)))).map(cardHTML).join('')}</div>
    ${footer()}
  </div>`;
}

function renderRumours(){
  const items=state.rumours.items;
  const counts=items.reduce((acc,item)=>{const key=feedVerdictMeta(item).verdict;acc[key]=(acc[key]||0)+1;return acc;},{});
  const negativeReviewCount=items.filter(item=>['rumour-false','rumour-context'].includes(rumourFinding(item).cls)).length;
  const refreshed=state.rumours.refreshedAt?new Date(state.rumours.refreshedAt).toLocaleString('en-IN'):'Waiting for first refresh';
  return `<div class="page wrap rumours-page">
    <div class="rumours-masthead">
      <div><div class="result-kicker">LATEST · ROLLING ${state.rumours.recencyDays||14}-DAY WINDOW</div><h1>Rumours, Circulating Sources & Fact Checks</h1><p>Each item keeps the published fact-check review and can now trace public posts, videos, or pages cited as carrying the rumour. When a timestamp is available, TRUTHSCAN identifies the earliest copy it could verify among those links—never an unproven “first uploader.”</p></div>
      <button class="btn btn-primary refresh-rumours" onclick="refreshRumours()" ${state.rumours.refreshing?'disabled':''}>${state.rumours.refreshing?'Refreshing live feeds…':'↻ REFRESH NOW'}</button>
    </div>
    <div class="rumour-summary">
      <div><b>${items.length}</b><span>reviews from latest ${state.rumours.recencyDays||14} days</span></div>
      <div><b>${negativeReviewCount}</b><span>external negative-review items awaiting the five-source claim check</span></div>
      <div><b>${counts['SUPPORTED BY VERIFIED NEWS SOURCE']||0}</b><span>supported by a reviewed source</span></div>
      <div><b>${counts['MORE VERIFICATION NEEDED']||0}</b><span>can be checked further inside TRUTHSCAN</span></div>
    </div>
    <div class="rumour-disclosure"><b>Five-source external-review policy:</b> TRUTHSCAN does not employ field reporters. A feed item is only one attributed review and remains More Verification Needed. The complete evidence check requires closely matching negative findings from at least five distinct named fact-checking organizations before showing the attributed false-or-misleading verdict. Multiple articles from one organization count once.</div>
    <div class="circulation-disclosure"><b>Circulation-source policy:</b> Open a card’s source trace to see the public posts, videos, or pages linked by its fact-checker. “Earliest” means the earliest reliably timestamped copy among those accessible cited links; it does not identify the creator unless the evidence explicitly establishes that.</div>
    <div class="rumour-toolbar"><span>Last refreshed: ${esc(refreshed)}${state.rumours.lastRefresh?` · ${state.rumours.lastRefresh.new_items||0} new · ${state.rumours.lastRefresh.updated_items||0} refreshed`:''}</span><span>Latest ${state.rumours.recencyDays||14} days · newest first · auto-updates every 5 minutes</span></div>
    ${state.rumours.error?`<div class="feed-alert">${esc(state.rumours.error)}</div>`:''}
    ${state.rumours.loading&&!items.length?`<div class="glass search-pending"><div class="search-spinner"></div><div><h3>Refreshing fact-check feeds…</h3><p>Retrieving the newest published reviews.</p></div></div>`:items.length?`<div class="rumour-grid">${items.map(rumourCard).join('')}</div>`:`<div class="glass empty"><div class="big">⌕</div><h3>No current reviews were retrieved</h3><p>Try Refresh Now. A temporary empty feed does not mean there are no circulating rumours.</p></div>`}
    ${state.rumours.warnings.length?`<details class="glass feed-warnings"><summary>Source warnings (${state.rumours.warnings.length})</summary><ul>${state.rumours.warnings.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details>`:''}
    ${footer()}
  </div>`;
}

function renderAnalyze(){
  const live=ARTICLES.filter(a=>a.isLive).slice(0,9);
  return `<div class="page wrap">
    <div class="section-head" style="margin-top:34px"><h2>🔎 Verify News</h2><span class="sub">Live evidence analysis</span></div>
    <p class="search-intro">Submit the news you actually want checked. TRUTHSCAN extracts its central claim and compares it with current reporting from independent publishers.</p>
    <div class="verify-input-grid">
      <div class="glass panel verify-input-card">
        <div class="verify-icon">Aa</div>
        <h3>Headline, claim, or news URL</h3>
        <p class="phint">Paste a headline, claim, news URL, YouTube/Shorts, TikTok, X, Reddit, or a public Instagram/Facebook post or Reel.</p>
        <textarea id="pasteInput" class="verify-textarea" placeholder="Paste a social-media link, news URL, headline, or claim…"></textarea>
        <button class="btn btn-primary btn-block" onclick="verifySubmittedText()">SEARCH & VERIFY EVIDENCE</button>
      </div>
      <div class="glass panel verify-input-card">
        <div class="verify-icon">▣</div>
        <h3>News screenshot</h3>
        <p class="phint">Upload a screenshot from a website, message, YouTube, Facebook, or Instagram. Local OCR runs first; weak results can be sent temporarily to the configured Gemini Vision service.</p>
        <div class="ocr-status ${state.system.ocrAvailable?'ready':state.system.checked?'unavailable':'checking'}"><span>${state.system.ocrAvailable?'✓':state.system.checked?'!':'…'}</span><div><b>${state.system.ocrAvailable?(state.system.ocrLanguages.includes('multilingual')?'PaddleOCR multilingual ready':'OCR ready'):state.system.checked?'OCR service unavailable':'Checking OCR service'}</b><small>${state.system.ocrAvailable?(state.system.ocrLanguages.includes('multilingual')?`Multilingual local recognition${state.system.ocrLanguages.includes('gemini-auto')?' · Gemini Vision fallback':''}`:`Local text recognition · ${state.system.ocrLanguages.includes('hin')?'English + Hindi':'English'}`):'You can still type the headline manually.'}</small></div></div>
        <input id="imageClaim" class="manual-claim" placeholder="Optional: type the headline if the screenshot is unclear">
        <div class="upload-zone" ondragover="event.preventDefault();this.classList.add('drag')" ondragleave="this.classList.remove('drag')" ondrop="handleImageDrop(event)">
          <div class="upload-mark">⇧</div>
          <b>Drop screenshot here</b>
          <span>PNG, JPEG, WebP, TIFF or BMP · max 10 MB</span>
          ${imageUploadButton('analyze','CHOOSE SCREENSHOT')}
        </div>
      </div>
      <div class="glass panel verify-input-card video-input-card">
        <div class="verify-icon">▶</div>
        <h3>Upload a video</h3>
        <p class="phint">Upload a short clip. TRUTHSCAN extracts spoken and visible claims, checks the main claim now, and lets you verify the other extracted claims individually.</p>
        <input id="videoClaim" class="manual-claim" placeholder="Optional: tell us the main claim to prioritize">
        <div class="upload-zone video-upload-zone" ondragover="event.preventDefault();this.classList.add('drag')" ondragleave="this.classList.remove('drag')" ondrop="handleVideoDrop(event)">
          <div class="upload-mark">▶</div>
          <b>Drop video here</b>
          <span>MP4, WebM, MOV, MKV, MPEG or MPG · max 50 MB</span>
          ${videoUploadButton('analyze','CHOOSE VIDEO')}
        </div>
        <small class="upload-privacy">The file is uploaded temporarily for audio/frame analysis and deleted from Gemini Files after processing.</small>
      </div>
    </div>
    <div class="verify-method-note"><b>Unified evidence check:</b> public links, uploaded videos, and screenshots are converted into checkable claims and compared with current publisher reporting and attributed fact-check sources. The main claim is checked automatically; additional extracted claims can be checked separately.</div>
    <div class="section-head" style="margin-top:34px"><h2 style="font-size:21px">Current News You Can Verify</h2><span class="sub">${state.live.loading?'Updating feeds…':`${live.length} live articles`}</span></div>
    ${live.length?`<div class="cards">${live.map(cardHTML).join('')}</div>`:`<div class="glass search-pending"><div class="search-spinner"></div><div><h3>Loading live articles…</h3><p>Current reports will appear here as soon as the feeds respond.</p></div></div>`}
    ${footer()}
  </div>`;
}

function filterResults(){
  const {q,cat,sort} = state.search;
  let res = state.live.connected ? ARTICLES.filter(a=>a.isLive) : ARTICLES.slice();
  const ql = q.trim().toLowerCase().replace(/^#/,'');
  if(ql){
    res = res.filter(a=>{
      const hay = (a.headline+' '+a.description+' '+a.category+' '+a.keywords.join(' ')+' '+a.topics.join(' ')).toLowerCase();
      return ql.split(/\s+/).some(word => hay.includes(word));
    });
  }
  if(cat!=='All'){
    res = res.filter(a=>a.category===cat || (cat==='World'&&a.category==='World'));
  }
  if(sort==='Newest') res.sort((a,b)=>ARTICLES.indexOf(a)-ARTICLES.indexOf(b));
  else if(sort==='Trending') res.sort((a,b)=>b.trending-a.trending);
  else if(sort==='Most Relevant' && ql){
    res.sort((a,b)=>score(b)-score(a));
    function score(a){const h=a.headline.toLowerCase();return (h.includes(ql)?3:0)+(a.category.toLowerCase().includes(ql)?2:0);}
  }
  return res;
}

function searchFactCheckReviewHTML(review,index){
  const negative=/false|fake|misleading|incorrect|fabricated|altered|morphed|manipulated|unrelated|out of context|no evidence|फर्जी|झूठ|भ्रामक|गलत|फेक/i.test(review.rating||'');
  const positive=/\btrue\b|correct|accurate|supported|सही|सच|सत्य/i.test(review.rating||'');
  const ratingClass=negative?'negative':positive?'positive':'review';
  const rawDate=review.review_date?new Date(review.review_date):null;
  const date=rawDate&&!Number.isNaN(rawDate.getTime())?rawDate.toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'}):'Review date unavailable';
  const url=/^https?:\/\//i.test(review.url||'')?review.url:'#';
  return `<a class="glass search-factcheck-card" href="${esc(url)}" target="_blank" rel="noopener noreferrer">
    <div class="search-factcheck-rank">CLOSEST REVIEW ${index+1}</div>
    <div class="factcheck-top"><span class="factchecker-name">${esc(review.publisher||'Fact checker')}</span><span class="fact-rating ${ratingClass==='negative'?'rating-false':''}">${esc(review.rating||'Review available')}</span></div>
    <h3>${esc(review.title||review.claim_text||'Fact-check review')}</h3>
    ${review.claim_text?`<p><b>Claim reviewed:</b> ${esc(review.claim_text)}</p>`:''}
    <div class="rmeta">${esc(date)}${review.structured?' · Structured publisher rating':' · Attributed external fact-check article'}</div>
    <small class="external-card-disclosure">External review by ${esc(review.publisher||'the named fact-checker')} · no TRUTHSCAN field reporting</small>
    <span class="review-link">Read the publisher’s evidence ↗</span>
  </a>`;
}

function searchAssessmentHTML(cleanQuery){
  const current=state.searchAssessment;
  if(!cleanQuery||current.query.toLowerCase()!==cleanQuery.toLowerCase())return '';
  if(current.loading){
    return `<section class="search-assessment-section"><div class="glass search-pending"><div class="search-spinner"></div><div><h3>Checking the closest fact-check reviews…</h3><p>Comparing “${esc(cleanQuery)}” with attributed reviews from the latest 14 days and live publisher coverage.</p></div></div></section>`;
  }
  if(current.error){
    return `<div class="feed-alert">Fact-check scan note: ${esc(current.error)} Live news matches are still shown below.</div>`;
  }
  const result=current.result;
  if(!result)return '';
  const reviews=result.fact_checks||[];
  const verdict=result.verdict||'NO VERDICT — INSUFFICIENT EVIDENCE';
  const verdictClass=verificationVerdictClass(verdict);
  const isDebunked=verdict===ATTRIBUTED_FALSE_VERDICT;
  const isDisputed=verdict==='DISPUTED OR MIXED';
  const negativeCount=Number(result.matching_negative_fact_checker_count||0);
  const minimumCheckers=Number(result.minimum_named_fact_checkers||5);
  const heading=isDebunked?`${negativeCount} named external fact-checkers meet the false-or-misleading policy`:isDisputed?'External fact-checkers returned mixed findings for the closest claim':negativeCount?`${negativeCount} of ${minimumCheckers} required named negative fact-check sources found`:reviews.length?'External fact-check reviews matching this search':'No attributed external review matched this search';
  return `<section class="search-assessment-section">
    <div class="glass search-verdict ${verdictClass}-panel">
      <div class="provenance-icon ${verdictClass}">${verificationVerdictIcon(verdict)}</div>
      <div><div class="result-kicker">RUMOUR & FACT-CHECK SCAN</div><h2>${heading}</h2><span class="verdict-badge ${verdictClass}">${esc(verdict)}</span><p>${esc(result.summary||'')}</p><small>The false-or-misleading outcome requires closely matching negative findings from at least ${minimumCheckers} distinct named external fact-check organizations. TRUTHSCAN has no field-reporting team. Missing coverage is not proof that a claim is fake.</small></div>
      <button class="btn btn-sm btn-primary" onclick="openSearchAssessment()">Open full evidence report</button>
    </div>
    ${reviews.length?`<div class="section-head search-review-head"><div><h2>Closest Current Fact-Check Reviews</h2><p class="section-deck">Published within the latest 14 days, with publisher, rating, correction, and original link.</p></div><span class="sub">${reviews.length} attributed review${reviews.length!==1?'s':''}</span></div><div class="factcheck-list search-factcheck-list">${reviews.map(searchFactCheckReviewHTML).join('')}</div>`:''}
  </section>`;
}

function renderSearch(){
  const {q}=state.search;
  const draft=state.search.draft??q;
  const cleanQuery=q.trim().replace(/^#/,'');
  const remoteMatches=Boolean(cleanQuery)&&state.searchRemote.query.toLowerCase()===cleanQuery.toLowerCase();
  let items=remoteMatches?state.searchRemote.ids.map(getArticle).filter(Boolean):filterResults();
  items=[...items].sort((a,b)=>new Date(b.publishedAt||0)-new Date(a.publishedAt||0));

  const assessmentMatches=Boolean(cleanQuery)&&state.searchAssessment.query.toLowerCase()===cleanQuery.toLowerCase();
  const assessment=assessmentMatches?state.searchAssessment.result:null;
  const externalReviews=assessment?.fact_checks||[];
  const reviewUrls=new Set(externalReviews.map(review=>String(review.url||'').split('#')[0].replace(/\/$/,'')));
  const indexedFacts=items.filter(item=>item.category==='Fact Check'&&(!cleanQuery||item.matchType==='best')&&!reviewUrls.has(String(item.url||'').split('#')[0].replace(/\/$/,'')));
  const newsItems=items.filter(item=>item.category!=='Fact Check'&&(!cleanQuery||item.matchType==='best'));
  const remoteLoading=Boolean(cleanQuery&&remoteMatches&&state.searchRemote.loading);
  const factsLoading=Boolean(cleanQuery&&assessmentMatches&&state.searchAssessment.loading);

  let newsHTML='';
  if(remoteLoading){
    newsHTML=`<section class="search-group"><div class="section-head"><h2>News</h2><span class="sub">Finding the latest matching reports</span></div><div class="glass search-pending"><div class="search-spinner"></div><div><h3>Searching current news…</h3><p>Looking for recently published reports about “${esc(cleanQuery)}”.</p></div></div></section>`;
  }else{
    newsHTML=`<section class="search-group"><div class="section-head"><h2>News</h2><span class="sub">${newsItems.length} latest matching article${newsItems.length!==1?'s':''}</span></div>${newsItems.length?`<div class="grid">${newsItems.map(resultHTML).join('')}</div>`:`<div class="glass empty compact-empty"><div class="big">📰</div><h3>No current matching news found</h3><p>No recently published report matched this text. This does not prove that the claim is false.</p></div>`}</section>`;
  }

  let factsHTML='';
  if(factsLoading){
    factsHTML=`<section class="search-group"><div class="section-head"><h2>Facts & Rumours</h2><span class="sub">Checking current reviews</span></div><div class="glass search-pending"><div class="search-spinner"></div><div><h3>Searching fact checks and rumours…</h3><p>Looking for recent attributed reviews of the submitted text.</p></div></div></section>`;
  }else{
    const factCount=externalReviews.length+indexedFacts.length;
    factsHTML=`<section class="search-group facts-rumours-group"><div class="section-head"><div><h2>Facts & Rumours</h2><p class="section-deck">Recent attributed fact checks and published reviews related to your text.</p></div><span class="sub">${factCount} matching review${factCount!==1?'s':''}</span></div>${externalReviews.length?`<div class="factcheck-list search-factcheck-list">${externalReviews.map(searchFactCheckReviewHTML).join('')}</div>`:''}${indexedFacts.length?`<div class="grid">${indexedFacts.map(resultHTML).join('')}</div>`:''}${!factCount?`<div class="glass empty compact-empty"><div class="big">?</div><h3>No current fact check or rumour review found</h3><p>No recent attributed review matched this text. Missing coverage is not proof that a claim is true or false.</p></div>`:''}${state.searchAssessment.error?`<div class="feed-alert">Fact-check search note: ${esc(state.searchAssessment.error)}</div>`:''}</section>`;
  }

  const newsCount=remoteLoading?'searching':String(newsItems.length);
  const factCount=factsLoading?'searching':String(externalReviews.length+indexedFacts.length);
  return `<div class="page wrap">
    <div class="section-head" style="margin-top:34px"><h2>🔎 Search News, Facts & Rumours</h2><span class="sub">${newsCount} news · ${factCount} facts/rumours</span></div>
    <p class="search-intro">Enter text to see the latest matching news and recent attributed fact-check or rumour coverage. Search does not display a TRUTHSCAN verdict.</p>
    <div class="glass panel" style="margin-bottom:26px">
      <div class="searchbar" style="margin-bottom:14px">
        <span class="mag">🔍</span>
        <input id="searchInput" value="${esc(draft)}" placeholder="Enter a headline, event, person, place, fact, or rumour..." autocomplete="off" />
        <button class="btn btn-primary" onclick="applySearch()">SEARCH</button>
      </div>
      <div class="search-image-row"><span>Have a screenshot instead?</span>${imageUploadButton('search','UPLOAD & VERIFY IMAGE')}</div>
    </div>
    ${cleanQuery?`<section class="search-query-banner" aria-live="polite"><span>YOUR SEARCH</span><h1>“${esc(q)}”</h1><p>${remoteLoading||factsLoading?'Searching latest news, facts, and rumours…':'Showing recent coverage based on this text.'}</p></section>`:''}
    ${newsHTML}
    ${factsHTML}
    ${footer()}
  </div>`;
}
function resultHTML(a){
  const factCheck=a.category==='Fact Check';
  const finding=factCheck?rumourFinding(a):null;
  return `<article class="glass result ${factCheck?'search-review-result':''}" onclick="openArticle('${a.id}')">
    <div class="rthumb"><span class="demo-tag" style="position:absolute;top:8px;left:8px;z-index:2">${factCheck?'ATTRIBUTED REVIEW':a.isLive?'LIVE NEWS':'DEMO'}</span><img src="${esc(a.image)}" ${newsImageAttrs(a)} alt=""></div>
    <div class="rbody">
      <span class="rcat">${factCheck?esc(finding.label):esc(a.category).toUpperCase()}</span>
      <h3>${esc(a.headline)}</h3>
      <div class="rmeta">${esc(a.source)} · ${esc(a.author)} · ${esc(a.date)}</div>
      <p class="rdesc">${esc(a.description)}</p>
      <div class="ractions" onclick="event.stopPropagation()">
        <button class="btn btn-sm" onclick="openArticle('${a.id}')">${factCheck?'⚖ View Fact-Check Details':'📖 View News Details'}</button>
      </div>
    </div>
  </article>`;
}

function articleProviderLabel(provider){
  const labels={
    publisher_rss:'Official publisher RSS feed',
    google_news_rss:'Google News RSS discovery',
    gnews_api:'GNews API adapter',
    newsapi:'NewsAPI adapter',
  };
  return labels[provider]||'TRUTHSCAN news feed';
}

function renderArticle(id){
  const a=getArticle(id); if(!a) return renderHome();
  const status=feedVerdictMeta(a);
  const factCheck=a.category==='Fact Check';
  const contextState=state.articleContext.articleId===id?state.articleContext:{articleId:id,loading:false,data:null,error:''};
  const sourceData=contextState.data;
  const feedSummary=String(a.description||a.body?.[0]||`${a.source} supplied the headline “${a.headline}” without a longer feed description.`).trim();
  const fallbackContext=(a.body||[]).filter(text=>String(text).trim()&&String(text).trim()!==feedSummary&&!String(text).startsWith('TRUTHSCAN displays'));
  const localMetadataSummary=`${a.source} published this ${a.category} item${a.author&&a.author!=='Publisher newsroom'?` under the byline of ${a.author}`:''}${a.publishedAt?` on ${a.date}`:''}. TRUTHSCAN received the headline and available summary through ${articleProviderLabel(a.provider).toLowerCase()}. This paragraph uses only the selected publisher's feed metadata.`;
  const sourceParagraphs=(sourceData?.paragraphs||[]).length?sourceData.paragraphs:[feedSummary,...fallbackContext,localMetadataSummary].filter((text,index,list)=>text&&list.indexOf(text)===index).slice(0,4);
  if(sourceParagraphs.length<2)sourceParagraphs.push(localMetadataSummary);
  const leadParagraph=String(sourceParagraphs[0]||feedSummary).trim();
  const publishedValue=sourceData?.published_at||a.publishedAt;
  const published=publishedValue?new Date(publishedValue):null;
  const exactPublished=published&&!Number.isNaN(published.getTime())?published.toLocaleString('en-IN',{day:'numeric',month:'long',year:'numeric',hour:'numeric',minute:'2-digit'}):a.date;
  const modified=sourceData?.modified_at?new Date(sourceData.modified_at):null;
  const exactModified=modified&&!Number.isNaN(modified.getTime())?modified.toLocaleString('en-IN',{day:'numeric',month:'long',year:'numeric',hour:'numeric',minute:'2-digit'}):'';
  const sourceAuthor=sourceData?.author||a.author||'Publisher newsroom';
  const sourceSection=sourceData?.section||a.category;
  const sourceTopics=(sourceData?.keywords||[]).length?sourceData.keywords:(a.topics||[]);
  const informationType=factCheck?'Attributed external fact-check review':'Publisher news report';
  const registryText=status.verdict==='SUPPORTED BY VERIFIED NEWS SOURCE'?'The publisher is included in TRUTHSCAN’s reviewed source registry.':status.verdict===ATTRIBUTED_FALSE_VERDICT||status.verdict==='FACT-CHECK REVIEW'?'This is an attributed external fact-check review.':status.verdict==='NEWS REPORT'?`This is a news report attributed to ${a.source}; rumour and false-claim thresholds do not apply to this article card.`:'This item should receive a complete evidence check before a firm conclusion.';
  const actionLabel=factCheck?'COMPARE THIS REVIEW WITH OTHER EVIDENCE':'CHECK THIS NEWS AGAINST OTHER SOURCES';
  const retrievalLabel=sourceData?.retrieval==='publisher_page'?'Publisher article page':'Publisher feed summary';
  const sourceNote=sourceData?.note||`${a.source} supplied the headline and summary shown here. No other publisher is used in this information section.`;

  let detailedInformation='';
  if(contextState.loading){
    detailedInformation=`<div class="glass search-pending article-source-loading"><div class="search-spinner"></div><div><h3>Loading information from ${esc(a.source)}…</h3><p>Retrieving readable context only from this article’s own publisher page.</p></div></div>`;
  }else{
    detailedInformation=`<section class="glass article-detailed-information">
      <div class="section-head"><div><div class="result-kicker">INFORMATION FROM ${esc(a.source.toUpperCase())}</div><h2>Detailed publisher information</h2></div><span class="sub">${sourceParagraphs.length} source paragraph${sourceParagraphs.length!==1?'s':''}</span></div>
      <div class="source-only-notice"><span>✓</span><p><b>Single-source information</b>${esc(sourceNote)}</p></div>
      <div class="article-information-paragraphs">${sourceParagraphs.map((text,index)=>`<article><h3>${esc(a.source)} · ${index===0?'Main account':`Detail ${index+1}`}</h3><p>${esc(text)}</p></article>`).join('')}</div>
      ${contextState.error?`<div class="source-context-note">The publisher page did not provide additional readable paragraphs. Showing the information supplied by ${esc(a.source)} through its feed.</div>`:''}
    </section>`;
  }

  return `<div class="page wrap"><div class="article article-expanded">
    <div class="backbar">
      <button class="btn btn-sm btn-ghost" onclick="backFromArticle()">← ${state.articleReturnPage==='verify-result'?'Back to Evidence Report':'Back'}</button>
      <span class="demo-pill"><span class="pulse"></span>${a.isLive?'LIVE FEED ARTICLE':'DEMO ARTICLE'}</span>
    </div>
    <img class="hero-img" src="${esc(a.image)}" ${newsImageAttrs(a)} alt="Editorial image for ${esc(a.headline)}">
    <div class="article-title-block">
      <span class="article-type-label">${esc(informationType)}</span>
      <h1>${esc(a.headline)}</h1>
      <p class="article-standfirst">${esc(leadParagraph)}</p>
    </div>
    <div class="amETA">
      <span class="cat-tag">${esc(sourceSection).toUpperCase()}</span>
      <span>🏢 ${esc(a.source)}</span><span>·</span><span>✍️ ${esc(sourceAuthor)}</span><span>·</span><span>🕒 ${esc(exactPublished)}</span>
    </div>

    <section class="article-understanding-grid">
      <div class="glass article-summary-panel">
        <div class="result-kicker">PUBLISHER OVERVIEW</div>
        <h2>What ${esc(a.source)} reports</h2>
        <p>${esc(leadParagraph)}</p>
        <small class="source-summary-note">This overview is taken from ${esc(a.source)}'s own article information, not from related publishers.</small>
      </div>
      <aside class="glass article-facts-panel">
        <div class="result-kicker">SOURCE DETAILS</div>
        <dl>
          <div><dt>Publisher</dt><dd>${esc(a.source)}</dd></div>
          <div><dt>Author</dt><dd>${esc(sourceAuthor)}</dd></div>
          <div><dt>Published</dt><dd>${esc(exactPublished)}</dd></div>
          ${exactModified?`<div><dt>Updated</dt><dd>${esc(exactModified)}</dd></div>`:''}
          <div><dt>Section</dt><dd>${esc(sourceSection)}</dd></div>
          <div><dt>Information from</dt><dd>${esc(retrievalLabel)}</dd></div>
          <div><dt>Discovered through</dt><dd>${esc(articleProviderLabel(a.provider))}</dd></div>
        </dl>
      </aside>
    </section>

    ${detailedInformation}

    <section class="article-evidence-explainer">
      <div class="article-feed-verdict ${status.cls}">${feedVerdictBadge(a)}<p>${esc(status.reason)}</p><small>Current feed-level status. This is separate from the source-only information above.</small></div>
      <div class="glass article-meaning"><div class="result-kicker">HOW TO UNDERSTAND THIS ITEM</div><h2>${esc(registryText)}</h2><p>${factCheck?`The rating or correction belongs to ${esc(a.source)}. TRUTHSCAN attributes the review and does not present it as its own field investigation.`:`The detailed paragraphs above come only from ${esc(a.source)}. TRUTHSCAN labels publisher information separately from its optional cross-source evidence check.`}</p></div>
    </section>

    ${factCheck&&a.backendId?`<section class="article-circulation-section"><div class="section-head"><div><div class="result-kicker">WHERE THE CLAIM CIRCULATED</div><h2>Public source trace</h2></div><span class="sub">Fact-checker-cited links</span></div>${rumourOriginHTML({id:a.backendId,headline:a.headline,source:a.source})}</section>`:''}

    ${sourceTopics.length?`<div class="section-head article-topic-head"><h2>Topics identified by ${esc(a.source)}</h2><span class="sub">Use a topic to search current coverage</span></div><div class="rel-topics">${sourceTopics.map(topic=>{const label=String(topic).replace(/^#/,'');return `<button class="chip" onclick="topicSearch(decodeURIComponent('${encodeURIComponent(label).replace(/'/g,'%27')}'))">${esc(label)}</button>`;}).join('')}</div>`:''}

    <div class="article-primary-action"><p>The article information above stays limited to ${esc(a.source)}. Use this separate action only when you want TRUTHSCAN to compare the claim with independent reporting and recent fact checks.</p><button class="btn btn-primary btn-lg btn-block" onclick="verifyArticle('${a.id}')">🔎 ${actionLabel}</button></div>
  </div>${footer()}</div>`;
}
function verificationVerdictClass(verdict){
  if(verdict==='SUPPORTED BY MULTIPLE SOURCES'||verdict==='SUPPORTED BY A VERIFIED NEWS SOURCE') return 'v-credible';
  if(verdict===ATTRIBUTED_FALSE_VERDICT) return 'v-mislead';
  if(verdict==='NEWS REPORTED BY NAMED PUBLISHERS')return 'v-news';
  return 'v-verify';
}
function verificationVerdictIcon(verdict){
  if(verdict==='SUPPORTED BY MULTIPLE SOURCES'||verdict==='SUPPORTED BY A VERIFIED NEWS SOURCE') return '✓';
  if(verdict===ATTRIBUTED_FALSE_VERDICT) return '✕';
  if(verdict==='DISPUTED OR MIXED') return '⇄';
  if(verdict.startsWith('REPORTED BY')||verdict==='NEWS REPORTED BY NAMED PUBLISHERS') return 'i';
  return '?';
}

const VERIFICATION_LOADING_PROFILES={
  text:{
    kicker:'CLAIM VERIFICATION',
    title:'Analyzing the submitted claim',
    summary:'Extracting the central factual statement before comparing it with current reporting and attributed reviews.',
    checks:[
      ['01','Identify the main factual claim','Separate the checkable statement from surrounding wording.'],
      ['02','Search current publisher reporting','Look for closely matching coverage from the latest 30 days.'],
      ['03','Search recent fact checks and rumours','Compare attributed reviews from the rolling 14-day window.'],
      ['04','Apply the evidence policy','Deduplicate publishers and evaluate the named-source requirements.'],
    ],
  },
  link:{
    kicker:'PUBLIC LINK VERIFICATION',
    title:'Retrieving and checking the public link',
    summary:'Reading the accessible post or page first, then checking the extracted claim against publisher and fact-check evidence.',
    checks:[
      ['01','Retrieve the public page or post','Use supported live access without attempting to read private content.'],
      ['02','Inspect available content','Read the title, caption and metadata, plus supported audio or frames when available.'],
      ['03','Extract the main checkable claim','Choose the central claim that can be compared with published evidence.'],
      ['04','Cross-check external evidence','Search current reporting and attributed fact-check organizations.'],
    ],
  },
  image:{
    kicker:'SCREENSHOT VERIFICATION',
    title:'Reading and checking the screenshot',
    summary:'Temporarily processing the image with multilingual local OCR, using Gemini Vision only if local recognition is weak, before searching the extracted wording.',
    checks:[
      ['01','Validate the uploaded image','Check the file and correct its recorded orientation.'],
      ['02','Read visible multilingual text','Run local PaddleOCR first and use Gemini Vision only when the local result is weak.'],
      ['03','Select the claim from the wording','Combine readable text with any optional claim supplied.'],
      ['04','Search publishers and fact checks','Compare the claim with current news and recent attributed reviews.'],
    ],
  },
  video:{
    kicker:'VIDEO CLAIM VERIFICATION',
    title:'Analyzing the uploaded video',
    summary:'Reading actual audio and visible frames, extracting checkable claims, then comparing the main claim with reporting and attributed fact checks.',
    checks:[
      ['01','Validate and upload the video','Accept a supported file up to 50 MB and create a temporary Gemini Files object.'],
      ['02','Analyze audio and visible frames','Extract specific factual claims and relevant on-screen text.'],
      ['03','Choose the central claim','Check the prioritized or first extracted claim automatically.'],
      ['04','Search external evidence','Compare it with current publishers and attributed fact-check sources.'],
    ],
  },
  article:{
    kicker:'ARTICLE CROSS-CHECK',
    title:'Cross-checking the publisher article',
    summary:'Using the selected article as the starting point while looking for independent matching reports and attributed reviews.',
    checks:[
      ['01','Load the selected article record','Use its publisher, headline, summary and publication information.'],
      ['02','Match independent reporting','Search for closely aligned coverage from other named publishers.'],
      ['03','Scan attributed fact-check reviews','Look for recent reviews that address the same central claim.'],
      ['04','Compare dates and source policy','Deduplicate sources and prepare the evidence-based outcome.'],
    ],
  },
};

function verificationLoadingProfile(inputType){
  return VERIFICATION_LOADING_PROFILES[inputType]||VERIFICATION_LOADING_PROFILES.text;
}

function verificationLoadingVisual(inputType){
  if(inputType==='image')return `<div class="type-visual visual-image" aria-hidden="true"><div class="image-corners"><span></span><span></span><span></span><span></span><div class="image-landscape"><i></i><b></b><em></em></div><div class="scan-sweep"></div></div><div class="visual-tag">OCR</div></div>`;
  if(inputType==='video')return `<div class="type-visual visual-video" aria-hidden="true"><div class="video-frame"><span>▶</span><i></i><div class="scan-sweep"></div></div><div class="visual-tag">AUDIO + FRAMES</div></div>`;
  if(inputType==='link')return `<div class="type-visual visual-link" aria-hidden="true"><div class="browser-frame"><div class="browser-bar"><i></i><i></i><i></i><span></span></div><div class="link-map"><span class="link-node n1"></span><span class="link-node n2"></span><span class="link-node n3"></span><i class="link-path p1"></i><i class="link-path p2"></i><b>↗</b></div><div class="scan-sweep"></div></div></div>`;
  if(inputType==='article')return `<div class="type-visual visual-article" aria-hidden="true"><div class="news-sheet back"></div><div class="news-sheet front"><b>TRUTHSCAN</b><span class="headline-line"></span><div class="news-columns"><i></i><i></i><i></i><i></i><i></i><i></i></div><div class="scan-sweep"></div></div><div class="source-pulse">✓</div></div>`;
  return `<div class="type-visual visual-text" aria-hidden="true"><div class="claim-sheet"><b>Aa</b><span></span><span></span><span></span><span class="short"></span><div class="scan-sweep"></div></div><div class="claim-focus"><i></i></div></div>`;
}

function renderVerificationLoading(){
  const inputType=state.verification.inputType||'text';
  const profile=verificationLoadingProfile(inputType);
  const stage=state.verification.stage||'The backend verification request is in progress';
  return `<div class="page wrap"><div class="glass analyze-load verify-load type-${esc(inputType)}">
    <div class="loading-context-grid">
      <div class="loading-visual-column">${verificationLoadingVisual(inputType)}<div class="loading-live-label"><span></span>LIVE PROCESSING</div></div>
      <div class="loading-copy"><div class="result-kicker">${profile.kicker}</div><h2>${profile.title}</h2><p class="lead">${esc(state.verification.inputLabel||'Evidence search')}</p><p class="loading-summary">${profile.summary}</p></div>
    </div>
    <div class="live-request-status" role="status" aria-live="polite"><div class="stage-pulse"><i></i></div><div><small>BACKEND STATUS</small><b>${esc(stage)}</b><span>This status comes from the active verification request. Results appear only after the backend completes.</span></div></div>
    <div class="verification-path"><div class="verification-path-head"><div><span>CHECK PATH</span><h3>Checks selected for this input</h3></div><small>Animated items are in progress, not completion indicators.</small></div><div class="verification-path-grid">${profile.checks.map((check,index)=>`<div class="verification-path-item" style="--path-delay:${index*.55}s"><span class="path-number">${check[0]}</span><div><b>${check[1]}</b><p>${check[2]}</p></div><i class="path-activity"></i></div>`).join('')}</div></div>
    <p class="loading-transparency">TRUTHSCAN does not simulate completed checks. The final report lists only the checks and external evidence actually returned by the verification service.</p>
  </div></div>`;
}

function renderSocialContext(sc){
  const claims=sc.extracted_claims||[];
  const visible=sc.visible_text||[];
  const analyzed=Boolean(sc.audiovisual_content_analyzed||sc.visual_content_analyzed);
  const mediaKind=sc.content_media_kind||'video';
  const status=analyzed
    ?(mediaKind==='image'?'ACTUAL ATTACHED IMAGE ANALYZED':'ACTUAL VIDEO CONTENT ANALYZED')
    :(sc.platform==='X'?'OFFICIAL PUBLIC POST TEXT RETRIEVED':'PUBLIC POST CONTENT RETRIEVED');
  return `<div class="glass social-context-card">
    <div class="social-platform">${esc(sc.platform)}</div>
    <div><div class="result-kicker">LIVE PUBLIC POST RETRIEVED</div><h3>${esc(sc.title)}</h3><p>${sc.author?'Published by '+esc(sc.author)+' · ':''}${esc(sc.resolver)}</p><small>Retrieved ${new Date(sc.retrieved_at).toLocaleString('en-IN')}</small></div>
    <a class="btn btn-sm" href="${esc(sc.source_url)}" target="_blank" rel="noopener noreferrer">Open post ↗</a>
    ${sc.official_api_note?`<div class="social-api-status ${sc.official_api_access_used?'api-used':'api-fallback'}"><b>${sc.official_api_access_used?'✓ OFFICIAL PLATFORM ACCESS USED':'PUBLIC CONTENT ACCESS USED'}</b><span>${esc(sc.official_api_note)}</span></div>`:''}
    <div class="social-analysis ${analyzed?'analyzed':'metadata-only'}">
      <div class="social-analysis-head"><span>${analyzed?'✓':'i'}</span><b>${status}</b>${sc.content_analysis_provider?`<small>${esc(sc.content_analysis_provider)}</small>`:''}</div>
      ${sc.content_summary?`<p>${esc(sc.content_summary)}</p>`:''}
      ${claims.length?`<div class="social-extract"><b>Claims extracted from the ${mediaKind==='image'?'attached image':'audio/frames'} (the first is searched in this report)</b><ol>${claims.map(x=>`<li>${esc(x)}</li>`).join('')}</ol></div>`:''}
      ${visible.length?`<details><summary>Visible on-screen text detected</summary><ul>${visible.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details>`:''}
      ${sc.content_analysis_notes?`<small class="social-caveat">Analysis note: ${esc(sc.content_analysis_notes)}</small>`:''}
      ${sc.content_analysis_error?`<small class="social-caveat">${esc(sc.content_analysis_error)}</small>`:''}
    </div>
  </div>`;
}

function renderMediaContext(mc){
  const claims=mc.extracted_claims||[];
  const visible=mc.visible_text||[];
  return `<div class="glass social-context-card uploaded-media-card">
    <div class="social-platform">VIDEO</div>
    <div><div class="result-kicker">UPLOADED VIDEO ANALYZED</div><h3>${esc(mc.filename||'Uploaded video')}</h3><p>${esc(mc.content_analysis_provider||'Video understanding')}</p></div>
    <div class="social-analysis analyzed">
      <div class="social-analysis-head"><span>✓</span><b>ACTUAL AUDIO AND FRAMES ANALYZED</b></div>
      ${mc.content_summary?`<p>${esc(mc.content_summary)}</p>`:''}
      ${claims.length?`<div class="social-extract"><b>Claims extracted from the video</b><ol>${claims.map(x=>`<li>${esc(x)}</li>`).join('')}</ol></div>`:''}
      ${visible.length?`<details><summary>Visible on-screen text detected</summary><ul>${visible.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details>`:''}
      ${mc.content_analysis_notes?`<small class="social-caveat">Analysis note: ${esc(mc.content_analysis_notes)}</small>`:''}
    </div>
  </div>`;
}

function renderVerificationResult(){
  const r=state.verification.result;
  if(!r){
    return `<div class="page wrap"><div class="glass empty" style="margin-top:42px"><div class="big">⚠️</div><h3>Verification could not be completed</h3><p>${esc(state.verification.error||'An unexpected error occurred.')}</p><button class="btn btn-primary" onclick="navigate('analyze')">Try Another Item</button></div>${footer()}</div>`;
  }
  const reported=(r.reported_by||[]);
  const recognizedReported=reported.filter(item=>item.recognized_publisher);
  const factChecks=(r.fact_checks||[]);
  const negativeCount=Number(r.matching_negative_fact_checker_count||0);
  const evidenceMode=r.evidence_mode||(reported.length&&!factChecks.length?'news_reporting':'claim_review');
  const isNewsReport=evidenceMode==='news_reporting';
  const reportSignals=(r.signals||[]);
  const reportChecks=(r.checks_performed||[]);
  const extractedClaims=(r.extracted_claims||[]);
  const additionalClaims=extractedClaims.map((claim,index)=>({claim,index})).filter(item=>item.claim&&item.claim!==r.query);
  const additionalClaimsHTML=additionalClaims.length?`<div class="glass panel additional-claims"><div class="result-kicker">OTHER CLAIMS FOUND</div><h3>Check another extracted claim</h3><p>The main claim above was checked automatically. Run a separate evidence search for any other claim so sources and verdicts are not mixed together.</p><div class="additional-claim-list">${additionalClaims.map(item=>`<div><span>${esc(item.claim)}</span><button class="btn btn-sm" onclick="verifyAdditionalClaim(${item.index})">CHECK THIS CLAIM</button></div>`).join('')}</div></div>`:'';
  const factCheckPublishers=[...new Set(factChecks.map(review=>review.publisher).filter(Boolean))];
  const factCheckComparisonHTML=`<div class="glass factcheck-comparison-summary">
    <div><div class="result-kicker">NEWS-TO-FACT-CHECK COMPARISON</div><h3>${factChecks.length?`${factChecks.length} closely related fact-check review${factChecks.length!==1?'s':''} found`:'No closely matching fact-check review found'}</h3><p>TRUTHSCAN compared the searched news claim with its connected structured and recognized fact-check sources, while keeping ordinary publisher coverage separate from fact-check conclusions.</p>${factCheckPublishers.length?`<small>Matching fact-check publishers: ${esc(factCheckPublishers.join(', '))}</small>`:'<small>No match is not proof that the news is true or false; a review may be unpublished, worded differently, local, or not yet indexed.</small>'}</div>
    <div class="comparison-counts"><span><b>${factChecks.length}</b> matching fact-check review${factChecks.length!==1?'s':''}</span><span><b>${recognizedReported.length}</b> reviewed news source${recognizedReported.length!==1?'s':''}</span><span><b>${reported.length}</b> matching publisher${reported.length!==1?'s':''}</span></div>
  </div>`;
  return `<div class="page wrap">
    <div class="backbar" style="margin-top:26px"><button class="btn btn-sm btn-ghost" onclick="navigate('analyze')">← Verify another item</button><span class="demo-pill"><span class="pulse"></span>PROVENANCE REPORT</span></div>
    <div class="glass provenance-head ${verificationVerdictClass(r.verdict)}-panel" style="margin-bottom:20px">
      <div class="provenance-icon ${verificationVerdictClass(r.verdict)}">${verificationVerdictIcon(r.verdict)}</div>
      <div><div class="result-kicker">${isNewsReport?'SOURCE-BASED NEWS REPORT':'ATTRIBUTED CLAIM-REVIEW OUTCOME'} · NO CONFIDENCE SCORE</div><span class="verdict-badge ${verificationVerdictClass(r.verdict)}">${esc(r.verdict)}</span><p class="verify-summary">${esc(r.summary)}</p><div class="provenance-counts"><span><b>${reported.length}</b> matching publisher${reported.length!==1?'s':''} shown</span><span><b>${factChecks.length}</b> matching fact-check review${factChecks.length!==1?'s':''}</span><span><b>${esc(r.input_type.toUpperCase())}</b> input</span></div></div>
    </div>
    ${!isNewsReport?`<div class="method-disclosure"><div class="method-disclosure-mark">i</div><div><b>${esc(r.assessment_basis||'ATTRIBUTED FACT-CHECK EVIDENCE')}</b><p>${esc(r.method_disclosure||'TRUTHSCAN attributes every displayed fact-check conclusion to its named publisher.')}</p>${negativeCount>0?`<div class="policy-progress"><strong>${negativeCount} / ${Number(r.minimum_named_fact_checkers||5)}</strong><span>distinct named external fact-checkers with closely matching negative findings</span></div>`:''}</div></div>`:''}
    <div class="glass panel claim-focus"><div class="result-kicker">CLAIM SEARCHED</div><h2>“${esc(r.query)}”</h2>${r.extracted_text?`<details><summary>View ${r.input_type==='image'?'text extracted from screenshot':r.input_type==='video'?'claims extracted from the uploaded video':r.input_type==='social'&&(r.social_context?.audiovisual_content_analyzed||r.social_context?.visual_content_analyzed)?'claims extracted from the post media':r.input_type==='social'?'live social caption/title':'submitted text'}</summary><pre>${esc(r.extracted_text)}</pre><small>${esc(r.extraction_method||'Text extraction')}</small></details>`:''}</div>
    ${factCheckComparisonHTML}
    ${r.social_context?renderSocialContext(r.social_context):''}
    ${r.media_context?renderMediaContext(r.media_context):''}
    ${additionalClaimsHTML}
    ${r.real_context?`<div class="glass real-context"><div class="real-context-label">WHAT THE EVIDENCE ESTABLISHES</div><p>${esc(r.real_context)}</p></div>`:''}

    <section class="evidence-section factcheck-section"><div class="section-head"><h2>Comparison With Fact-Checking Sources</h2><span class="sub">${factChecks.length} attributed review${factChecks.length!==1?'s':''}</span></div>
      ${factChecks.length?`<div class="factcheck-list">${factChecks.map(f=>`<a class="glass factcheck-item" href="${esc(/^https?:\/\//i.test(f.url||'')?f.url:'#')}" target="_blank" rel="noopener noreferrer"><div class="factcheck-top"><span class="factchecker-name">${esc(f.publisher)}</span><span class="fact-rating ${/false|fake|misleading|incorrect|फर्जी|गलत|भ्रामक/i.test(f.rating)?'rating-false':''}">${esc(f.rating)}</span></div><h3>${esc(f.title)}</h3>${f.claim_text?`<p><b>Claim reviewed:</b> ${esc(f.claim_text)}</p>`:''}<div class="rmeta">${f.review_date?new Date(f.review_date).toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'}):'Review date unavailable'}${f.site?' · '+esc(f.site):''}${f.structured?' · Structured ClaimReview rating':' · Attributed external fact-check discovery'}</div><small class="external-card-disclosure">Finding published by ${esc(f.publisher)} · TRUTHSCAN did not perform field reporting</small><span class="review-link">Read ${esc(f.publisher)}’s full evidence ↗</span></a>`).join('')}</div>`:`<div class="glass empty compact-empty"><div class="big">⌕</div><h3>No closely matching fact-check review found</h3><p>TRUTHSCAN searched its connected fact-check sources but found no sufficiently close review for this news claim. This is not proof that the claim is true or false, and no negative finding is inferred from zero matches.</p></div>`}
    </section>

    <section class="evidence-section"><div class="section-head"><h2>Who Reported This News?</h2><span class="sub">${reported.length} publisher${reported.length!==1?'s':''}</span></div>
      ${reported.length?`<p class="search-note">${recognizedReported.length?`${recognizedReported.length} result${recognizedReported.length!==1?'s':''} came from TRUTHSCAN’s reviewed source registry. One strongly matching verified source is enough for provisional support unless an attributed correction or debunk is found.`:'Named coverage was found, but no result matched TRUTHSCAN’s reviewed source registry strongly enough for the one-source supported policy.'}</p><div class="evidence-list">${reported.map((e,index)=>`<button type="button" class="glass evidence-item" onclick="openReportedArticle(${index})" aria-label="View details from ${esc(e.source)}"><div><div class="evidence-badges"><span class="publisher-badge">${esc(e.source)}</span>${e.recognized_publisher?'<span class="recognized-badge">✓ VERIFIED NEWS SOURCE</span>':''}</div><h3>${esc(e.headline)}</h3><p>${esc(e.description||'No additional publisher summary was supplied with this report.')}</p><div class="rmeta">${e.published_at?timeAgo(e.published_at):'Recent'} · ${esc(e.category||'News')}</div><span class="evidence-card-action">VIEW PUBLISHER DETAILS</span></div><span class="open-source" aria-hidden="true">→</span></button>`).join('')}</div>`:`<div class="glass empty compact-empty"><div class="big">?</div><h3>No independent matching publisher found</h3><p>The claim may be local, breaking, private, incorrectly worded, or not yet indexed. No fake/real label has been inferred.</p></div>`}
    </section>

    <div class="analysis-grid" style="margin-top:24px"><div class="glass panel"><h3>🧭 ${isNewsReport?'Reporting Summary':'Evidence Summary'}</h3><div class="signal-list">${reportSignals.map(s=>`<div class="verify-signal sig-${s.status}"><span>${s.status==='support'?'✓':s.status==='warning'?'⚠':'i'}</span><div><b>${esc(s.title)}</b><p>${esc(s.detail)}</p></div></div>`).join('')}</div></div><div class="glass panel"><h3>✓ Checks Performed</h3><ul class="check-list">${reportChecks.map(c=>`<li>✓ ${esc(c)}</li>`).join('')}</ul></div></div>
    <div class="glass panel important-information"><h3>Remember These</h3><ul>${(r.important_information||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>
    <div class="verify-again"><button class="btn btn-primary" onclick="navigate('analyze')">Verify Another News Item</button>${imageUploadButton('result','UPLOAD ANOTHER SCREENSHOT')}${videoUploadButton('result','UPLOAD ANOTHER VIDEO')}</div>
    ${footer()}
  </div>`;
}

function passwordInputHTML(id,label,autocomplete,placeholder){
  return `<div class="auth-field"><label for="${id}">${label}</label><div class="auth-input-wrap"><input id="${id}" type="password" autocomplete="${autocomplete}" minlength="8" maxlength="128" required placeholder="${placeholder}" aria-describedby="${id}Help"><button class="password-toggle" type="button" onclick="togglePasswordVisibility('${id}',this)" aria-label="Show ${label.toLowerCase()}">SHOW</button></div><small id="${id}Help" class="field-help"></small></div>`;
}

function enabledSocialLoginHTML(){
  const buttons=[];
  if(state.auth.providers.google)buttons.push(`<button class="social-auth-btn" type="button" onclick="startSocialLogin('google')"><b>G</b><span>Continue with Google</span></button>`);
  if(state.auth.providers.meta)buttons.push(`<button class="social-auth-btn" type="button" onclick="startSocialLogin('meta')"><b>f</b><span>Continue with Meta</span></button>`);
  if(!buttons.length)return '';
  return `<div class="auth-divider"><span>OR USE A CONNECTED ACCOUNT</span></div><div class="social-auth ${buttons.length===1?'single':''}">${buttons.join('')}</div>`;
}

function renderSignup(){
  const mode=state.auth.mode||'signup';
  if(state.user&&mode!=='reset'){
    const joined=state.user.created_at?new Date(state.user.created_at).toLocaleDateString('en-IN',{day:'numeric',month:'long',year:'numeric'}):'Recently';
    const verified=Boolean(state.user.email_verified);
    const activeTheme=state.preferences.theme||INITIAL_THEME;
    return `<div class="page wrap account-page"><div class="account-shell signed-in-shell">
      <div class="account-editorial"><div class="account-eyebrow">SECURE READER ACCOUNT</div><h1>Your TRUTHSCAN account</h1><p>Account access is protected by a server-side session. Passwords are never stored as readable text, and verification links are single-use.</p><div class="account-trust-grid"><div><b>600,000</b><span>PBKDF2 password-hashing rounds</span></div><div><b>HttpOnly</b><span>revocable session cookie</span></div></div><ul><li>Email-ownership verification</li><li>Expiring password-recovery links</li><li>Persistent authentication rate limits</li></ul></div>
      <div class="glass account-card"><div class="account-avatar-large">${esc(accountInitials(state.user.name))}</div><div class="account-status-line ${verified?'verified':'pending'}"><span class="status-dot"></span>${verified?'Signed in · email verified':'Signed in · email verification pending'}</div><h2>${esc(state.user.name)}</h2><p>${esc(state.user.email)}</p>
        <span class="verification-badge ${verified?'verified':'unverified'}">${verified?'✓ EMAIL VERIFIED':'! EMAIL VERIFICATION REQUIRED'}</span>
        ${state.auth.error?`<div class="auth-message error" role="alert">${esc(state.auth.error)}</div>`:''}${state.auth.message?`<div class="auth-message success" role="status">${esc(state.auth.message)}</div>`:''}
        ${!verified&&state.auth.providers.checked&&!state.auth.providers.email&&!state.auth.providers.development?'<div class="auth-message error" role="alert"><b>EMAIL DELIVERY NOT CONFIGURED</b><span>This account can sign in, but it cannot receive its verification email until SMTP is configured by the deployment administrator.</span></div>':''}
        ${state.auth.actionUrl?`<a class="development-link" href="${esc(state.auth.actionUrl)}">Open one-time development link</a>`:''}
        <div class="account-facts"><span><b>Member since</b>${esc(joined)}</span><span><b>Session protection</b>HttpOnly · SameSite Lax</span></div>
        ${!verified?`<button class="btn btn-block" onclick="resendVerification()" ${state.auth.loading?'disabled':''}>${state.auth.loading?'Preparing secure link…':'Resend verification email'}</button>`:''}
        <button class="btn btn-primary btn-block" onclick="navigate('home')">Continue to TRUTHSCAN</button><button class="btn btn-block signout-btn" onclick="logoutAccount()">Sign out of this device</button></div>
    </div>
    <section class="glass profile-settings" aria-labelledby="profileSettingsTitle">
      <div class="settings-heading"><div><div class="account-eyebrow">PROFILE SETTINGS</div><h2 id="profileSettingsTitle">Reading appearance</h2><p>Choose a news-centric theme for this browser. Your preference is applied immediately and remembered on this device.</p></div><span class="settings-saved">SAVED LOCALLY</span></div>
      <div class="theme-options" role="radiogroup" aria-label="News theme">
        <button type="button" class="theme-option ${activeTheme==='newsprint'?'selected':''}" role="radio" aria-checked="${activeTheme==='newsprint'}" onclick="setTheme('newsprint')">
          <span class="theme-preview newsprint-preview" aria-hidden="true"><i></i><b></b><em></em><small></small></span>
          <span class="theme-option-copy"><b>Newsprint</b><small>Warm paper, editorial serif headlines and classic newsroom red.</small></span><span class="theme-check">${activeTheme==='newsprint'?'✓':'○'}</span>
        </button>
        <button type="button" class="theme-option ${activeTheme==='midnight'?'selected':''}" role="radio" aria-checked="${activeTheme==='midnight'}" onclick="setTheme('midnight')">
          <span class="theme-preview midnight-preview" aria-hidden="true"><i></i><b></b><em></em><small></small></span>
          <span class="theme-option-copy"><b>Midnight Desk</b><small>Deep newsroom navy, bright reading text and calm breaking-news accents.</small></span><span class="theme-check">${activeTheme==='midnight'?'✓':'○'}</span>
        </button>
      </div>
    </section>
    ${footer()}</div>`;
  }

  const signup=mode==='signup',login=mode==='login',forgot=mode==='forgot',reset=mode==='reset';
  const title=signup?'Create your reader account':login?'Welcome back':forgot?'Recover your account':'Choose a new password';
  const kicker=signup?'SECURE SIGN UP':login?'SECURE SIGN IN':forgot?'PASSWORD RECOVERY':'SECURE PASSWORD RESET';
  const editorialTitle=forgot||reset?'Recover access without compromising security.':'One secure account for the evidence desk.';
  const editorialCopy=forgot||reset?'Recovery links are single-use, expire automatically, and never expose your password to TRUTHSCAN staff.':'Create an account or sign in without interrupting access to public news search and verification.';
  const draft=state.auth.draft||{name:'',email:''};
  const strengthHTML=`<div class="password-strength" id="passwordStrength"><div class="strength-head"><span>Password strength</span><b>Not entered</b></div><div class="strength-track"><i></i></div><div class="password-rules"><span data-rule="length">8+ characters</span><span data-rule="case">Upper + lower case</span><span data-rule="number">Number</span><span data-rule="symbol">Symbol</span></div></div>`;
  const emailField=`<div class="auth-field"><label for="authEmail">Email address</label><input id="authEmail" type="email" autocomplete="email" maxlength="254" required placeholder="you@example.com" value="${esc(draft.email||'')}" oninput="rememberAuthDraft('email',this.value)" aria-describedby="authEmailHelp"><small id="authEmailHelp" class="field-help">Used for verification, recovery, and account security.</small></div>`;
  const socialHTML=(!forgot&&!reset)?enabledSocialLoginHTML():'';
  const authReadinessHTML=!state.auth.providers.checked?'':state.auth.providers.email
    ?'<div class="auth-readiness ready"><span>✓</span><div><b>EMAIL VERIFICATION READY</b><small>New users can receive verification and password-recovery emails.</small></div></div>'
    :state.auth.providers.development
      ?'<div class="auth-readiness development"><span>i</span><div><b>LOCAL DEVELOPMENT MODE</b><small>Email delivery is not configured, so one-time local verification and recovery links are shown only on this device.</small></div></div>'
      :'<div class="auth-readiness warning"><span>!</span><div><b>EMAIL DELIVERY REQUIRES SETUP</b><small>Password sign-in works, but public users cannot complete email verification or password recovery until the deployment administrator configures SMTP.</small></div></div>';

  return `<div class="page wrap account-page"><div class="account-shell">
    <div class="account-editorial"><div class="account-eyebrow">TRUTHSCAN READER ACCESS</div><h1>${editorialTitle}</h1><p>${editorialCopy}</p><div class="account-trust-grid"><div><b>Private</b><span>Provider secrets remain server-side</span></div><div><b>Rate-limited</b><span>Protection against repeated attempts</span></div></div><ul><li>Salted PBKDF2-SHA256 password storage</li><li>Single-use verification and recovery links</li><li>Revocable HttpOnly session cookies</li><li>News search remains available without an account</li></ul></div>
    <div class="glass auth-card">
      ${!forgot&&!reset?`<div class="auth-tabs" role="tablist" aria-label="Account access"><button role="tab" aria-selected="${signup}" class="${signup?'active':''}" onclick="setAuthMode('signup')">Create account</button><button role="tab" aria-selected="${login}" class="${login?'active':''}" onclick="setAuthMode('login')">Sign in</button></div>`:`<button class="auth-back" onclick="setAuthMode('login')">← Back to sign in</button>`}
      <div class="auth-heading"><div class="result-kicker">${kicker}</div><h2>${title}</h2><p>${signup?'Verify your email after registration to complete account setup.':login?'Use the email and password registered with TRUTHSCAN.':forgot?'Enter your registered email to request a 30-minute recovery link.':'Your new password will revoke existing login sessions.'}</p></div>
      ${authReadinessHTML}
      <div class="auth-live-region" aria-live="polite">${state.auth.error?`<div class="auth-message error" role="alert"><b>We could not continue</b><span>${esc(state.auth.error)}</span></div>`:''}${state.auth.message?`<div class="auth-message success" role="status"><b>Request completed</b><span>${esc(state.auth.message)}</span></div>`:''}</div>
      ${state.auth.actionUrl?`<a class="development-link" href="${esc(state.auth.actionUrl)}">Open one-time development link</a>`:''}
      ${forgot?`<form class="auth-form" onsubmit="submitForgotPassword(event)" novalidate>${emailField}<button class="btn btn-primary btn-block auth-submit" type="submit" ${state.auth.loading?'disabled':''}>${state.auth.loading?'<span class="button-spinner"></span> PREPARING SECURE LINK…':'SEND RECOVERY LINK'}</button></form>`:
      reset?`<form class="auth-form" onsubmit="submitPasswordReset(event)" novalidate>${passwordInputHTML('authPassword','New password','new-password','At least 8 characters')}${strengthHTML}${passwordInputHTML('authConfirm','Confirm new password','new-password','Repeat your new password')}<button class="btn btn-primary btn-block auth-submit" type="submit" ${state.auth.loading?'disabled':''}>${state.auth.loading?'<span class="button-spinner"></span> RESETTING…':'RESET PASSWORD SECURELY'}</button></form>`:
      `<form class="auth-form" onsubmit="${signup?'submitSignup(event)':'submitLogin(event)'}" novalidate>
        ${signup?`<div class="auth-field"><label for="authName">Full name</label><input id="authName" autocomplete="name" minlength="2" maxlength="80" required placeholder="Your full name" value="${esc(draft.name||'')}" oninput="rememberAuthDraft('name',this.value)" aria-describedby="authNameHelp"><small id="authNameHelp" class="field-help">Displayed only inside your account workspace.</small></div>`:''}
        ${emailField}
        ${passwordInputHTML('authPassword','Password',signup?'new-password':'current-password',signup?'Create a secure password':'Enter your password')}
        ${signup?`${strengthHTML}${passwordInputHTML('authConfirm','Confirm password','new-password','Repeat your password')}`:`<button type="button" class="forgot-link" onclick="setAuthMode('forgot')">Forgot your password?</button>`}
        <button class="btn btn-primary btn-block auth-submit" type="submit" ${state.auth.loading?'disabled':''}>${state.auth.loading?'<span class="button-spinner"></span> PLEASE WAIT…':signup?'CREATE SECURE ACCOUNT':'SIGN IN SECURELY'}</button>
      </form>`}
      ${socialHTML}
      <div class="auth-security-note"><span>⌾</span><p><b>Protected connection</b> Authentication uses server-side sessions. Passwords, reset tokens, and provider secrets are never stored in browser storage.</p></div>
    </div>
  </div>${footer()}</div>`;
}
function renderAbout(){
  const ocrStatus=state.system.checked?(state.system.ocrAvailable?(state.system.ocrLanguages.includes('multilingual')?'Multilingual PaddleOCR is available, with Gemini Vision used only when local recognition is weak.':'Screenshot OCR is available.'):'Screenshot OCR is currently unavailable on this server.'):'Screenshot OCR status is being checked.';
  return `<div class="page about-page">
    <section class="about-hero">
      <div class="wrap about-hero-inner">
        <div><div class="about-kicker">ABOUT TRUTHSCAN</div><h1>News discovery with transparent, source-based verification.</h1><p>TRUTHSCAN is an AI-assisted news discovery and evidence-verification application. It brings together current publisher reporting, attributed fact-check reviews, and user-submitted text, links, or screenshots. AI helps extract and organize claims; visible evidence remains linked to named external sources.</p><div class="about-actions"><button class="btn btn-primary" onclick="navigate('search')">Search News, Facts & Rumours</button><button class="btn" onclick="navigate('analyze')">Analyze a Claim</button></div></div>
        <div class="about-mark" aria-hidden="true">${truthscanMark()}</div>
      </div>
    </section>

    <div class="wrap about-content">
      <section class="about-intro-grid">
        <article class="glass about-card"><span>01</span><h2>What TRUTHSCAN does</h2><p>It searches current reporting and recent fact checks, compares claims with related coverage, deduplicates publishers, and presents named sources so readers can inspect the evidence.</p></article>
        <article class="glass about-card"><span>02</span><h2>Where information comes from</h2><p>Coverage is discovered through Google News RSS, official publisher RSS feeds, and optional configured news or fact-check API adapters. Headlines and summaries remain the property of their publishers.</p></article>
        <article class="glass about-card"><span>03</span><h2>What TRUTHSCAN does not do</h2><p>TRUTHSCAN does not employ reporters, send people to locations, interview witnesses, or conduct field or ground investigations. It does not monitor private profiles and does not replace original reporting.</p></article>
      </section>

      <section class="glass about-policy">
        <div class="about-section-heading"><div><span>VERIFICATION POLICY</span><h2>How evidence outcomes are decided</h2></div><p>No confidence percentage is used as the principal truth metric.</p></div>
        <div class="about-policy-grid">
          <div><b>SUPPORTED</b><p>A strongly matching report from a publisher in TRUTHSCAN's reviewed source registry can support a claim when no attributable correction or debunk is found. This is source-based support, not an absolute guarantee.</p></div>
          <div><b>MORE VERIFICATION NEEDED</b><p>Related coverage, weak matches, missing evidence, or fewer than the required independent negative reviews remain unresolved. Missing coverage is never treated as proof that a claim is false.</p></div>
          <div><b>FALSE OR MISLEADING</b><p>This outcome requires closely matching negative findings from at least five distinct named external fact-check organizations. Duplicate articles from one organization count only once.</p></div>
        </div>
      </section>

      <section class="about-method-grid">
        <div class="about-method-copy"><span class="about-kicker">HOW IT WORKS</span><h2>AI-assisted analysis, with sources kept visible.</h2><p>TRUTHSCAN can extract a claim from submitted text, supported public links, or screenshots. It searches external coverage, groups evidence by publisher, separates current news from fact checks and rumours, and explains why an outcome was or was not reached.</p><ul><li>Current text search: publisher news from the latest 30 days</li><li>Current fact checks and rumours: rolling 14-day window</li><li>Screenshot reading: multilingual local PaddleOCR with weak-result Gemini Vision fallback</li><li>Every evidence item retains its publisher name and original link</li></ul></div>
        <aside class="glass about-status"><div class="about-status-icon">${truthscanMark()}</div><div><b>SCREENSHOT VERIFICATION</b><p>${esc(ocrStatus)}</p></div><div><b>ACCOUNT SECURITY</b><p>Passwords use salted PBKDF2-SHA256 hashing. Sessions are server-side, revocable, and stored in HttpOnly cookies.</p></div><div><b>READER PRIVACY</b><p>Uploaded screenshots are processed locally first. When local OCR is weak and Gemini is configured, the image is sent temporarily to Google for OCR; TRUTHSCAN does not intentionally retain a permanent screenshot library.</p></div></aside>
      </section>

      <section class="about-limits">
        <div><span class="about-kicker">IMPORTANT INFORMATION</span><h2>Remember what the evidence establishes.</h2></div><p>Search coverage depends on publisher availability, indexing, publication dates, wording, language, and accessible metadata. OCR uses orientation correction, multilingual PaddleOCR, and a weak-result Gemini Vision fallback, but extracted wording should still be reviewed. Publishers and fact-checkers can also correct their work. Readers should open original sources and consult primary records before making consequential decisions.</p>
      </section>
    </div>
    ${footer()}
  </div>`;
}

function renderHistory(){
  const items=state.verificationHistory;
  return `<div class="page wrap"><div class="section-head" style="margin-top:34px"><h2>🗂️ Verification History</h2><span class="sub">${items.length} evidence report${items.length!==1?'s':''}</span></div><p style="color:var(--muted);margin:-8px 0 22px">Reports created in this browser session. No confidence percentages are used.</p>${items.length?`<div class="grid">${items.map((r,i)=>`<button class="glass provenance-history" onclick="openVerificationHistory(${i})"><span class="provenance-icon ${verificationVerdictClass(r.verdict)}">${verificationVerdictIcon(r.verdict)}</span><span><b>${esc(r.query)}</b><small>${esc(r.verdict)} · ${(r.reported_by||[]).length} publishers · ${(r.fact_checks||[]).length} fact checks</small></span><span class="open-source">→</span></button>`).join('')}</div>`:`<div class="glass empty"><div class="big">🗂️</div><h3>No verification reports yet</h3><p>Verify a headline, live article, URL, or screenshot to build your evidence history.</p><button class="btn btn-primary" onclick="navigate('analyze')">Verify News</button></div>`}${footer()}</div>`;
}

function openVerificationHistory(index){
  const result=state.verificationHistory[index];
  if(!result)return;
  state.verification={loading:false,result,error:'',inputLabel:'History',inputType:result.input_type||'text',stage:'Completed'};
  navigate('verify-result');
}
window.openVerificationHistory=openVerificationHistory;

/* Legacy simulated score screens removed: live reports use attributed provenance. */

/* ---------- footer ---------- */
function footer(){
  return `<footer class="footer wrap">
    <div style="display:flex;gap:14px;flex-wrap:wrap;align-items:center;justify-content:space-between">
      <div><span class="fbrand">TRUTHSCAN</span> — Discover What's Trending. Verify What You Read. <button class="footer-about-link" onclick="navigate('about')">About TRUTHSCAN</button></div>
      <span class="demo-pill"><span class="pulse"></span>LIVE HEADLINES · EVIDENCE CHECKS · NOT DEFINITIVE</span>
    </div>
    <p style="margin:14px 0 0;max-width:780px">Live headlines and summaries remain the property of their publishers. Verification reports measure cross-source evidence and explain what that evidence establishes; they are not absolute declarations of truth. Open original and primary sources before making consequential decisions.</p>
  </footer>`;
}

/* =====================================================================
   RENDER dispatcher
   ===================================================================== */
function render(opts={}){
  const activeId=document.activeElement?.id||'';
  const selectionStart=typeof document.activeElement?.selectionStart==='number'?document.activeElement.selectionStart:null;
  const selectionEnd=typeof document.activeElement?.selectionEnd==='number'?document.activeElement.selectionEnd:null;
  let html='';
  switch(state.page){
    case 'home': html=renderHome(); break;
    case 'trending': html=renderTrending(); break;
    case 'rumours': html=renderRumours(); break;
    case 'reddit': html=renderReddit(); break;
    case 'reddit-post': html=renderRedditPost(); break;
    case 'rumour-source': html=renderRumourSource(); break;
    case 'search': html=renderSearch(); break;
    case 'analyze': html=renderAnalyze(); break;
    case 'verify-loading': html=renderVerificationLoading(); break;
    case 'verify-result': html=renderVerificationResult(); break;
    case 'signup': html=renderSignup(); break;
    case 'history': html=renderHistory(); break;
    case 'about': html=renderAbout(); break;
    case 'article': html=renderArticle(opts.id||state._articleId); break;
    default: html=renderHome();
  }
  app.innerHTML=html;

  // hydrate special pages
  if(state.page==='home'){
    const inp=$('#homeSearch');
    if(inp){
      inp.addEventListener('input',e=>rememberSearchDraft(e.target.value));
      inp.addEventListener('keydown',e=>{if(e.key==='Enter')doHomeSearch();});
      if(activeId==='homeSearch'){
        inp.focus();
        const start=Math.min(selectionStart??inp.value.length,inp.value.length);
        const end=Math.min(selectionEnd??start,inp.value.length);
        inp.setSelectionRange(start,end);
      }
    }
  }
  if(state.page==='search'){
    const inp=$('#searchInput');
    if(inp){
      inp.addEventListener('input',e=>rememberSearchDraft(e.target.value));
      inp.addEventListener('keydown',e=>{if(e.key==='Enter')applySearch();});
      inp.focus();
      if(activeId==='searchInput'){
        const start=Math.min(selectionStart??inp.value.length,inp.value.length);
        const end=Math.min(selectionEnd??start,inp.value.length);
        inp.setSelectionRange(start,end);
      }else inp.setSelectionRange(inp.value.length,inp.value.length);
    }
  }
  if(state.page==='analyze'){
    const inp=$('#pasteInput'); if(inp) inp.addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();verifySubmittedText();}});
  }
  if(state.page==='signup') hydrateAuthPage();
}

/* =====================================================================
   ACTIONS
   ===================================================================== */
function rememberAuthDraft(key,value){
  if(!['name','email'].includes(key))return;
  state.auth.draft={...(state.auth.draft||{}),[key]:value};
}
window.rememberAuthDraft=rememberAuthDraft;

function togglePasswordVisibility(id,button){
  const input=document.getElementById(id);
  if(!input)return;
  const reveal=input.type==='password';
  input.type=reveal?'text':'password';
  button.textContent=reveal?'HIDE':'SHOW';
  button.setAttribute('aria-label',`${reveal?'Hide':'Show'} ${id==='authConfirm'?'password confirmation':'password'}`);
  input.focus();
}
window.togglePasswordVisibility=togglePasswordVisibility;

function passwordStrength(value){
  const rules={
    length:value.length>=8,
    case:/[a-z]/.test(value)&&/[A-Z]/.test(value),
    number:/\d/.test(value),
    symbol:/[^A-Za-z0-9]/.test(value),
  };
  let score=Object.values(rules).filter(Boolean).length+(value.length>=12?1:0);
  if(!value)return {score:0,label:'Not entered',level:'empty',rules};
  if(score<=1)return {score:1,label:'Weak',level:'weak',rules};
  if(score<=3)return {score:2,label:'Fair',level:'fair',rules};
  if(score===4)return {score:3,label:'Good',level:'good',rules};
  return {score:4,label:'Strong',level:'strong',rules};
}

function updatePasswordFeedback(){
  const password=$('#authPassword');
  const confirm=$('#authConfirm');
  const meter=$('#passwordStrength');
  if(password&&meter){
    const result=passwordStrength(password.value);
    meter.className=`password-strength strength-${result.level}`;
    const label=$('.strength-head b',meter);if(label)label.textContent=result.label;
    const bar=$('.strength-track i',meter);if(bar)bar.style.width=`${result.score*25}%`;
    Object.entries(result.rules).forEach(([rule,passed])=>{
      const item=$(`[data-rule="${rule}"]`,meter);if(item)item.classList.toggle('passed',passed);
    });
  }
  if(password&&confirm){
    const help=$('#authConfirmHelp');
    const mismatch=Boolean(confirm.value)&&password.value!==confirm.value;
    confirm.setCustomValidity(mismatch?'Passwords do not match.':'');
    if(help){
      help.textContent=!confirm.value?'':mismatch?'Passwords do not match.':'Passwords match.';
      help.className=`field-help ${!confirm.value?'':mismatch?'invalid':'valid'}`;
    }
  }
}

function hydrateAuthPage(){
  const password=$('#authPassword');
  const confirm=$('#authConfirm');
  if(password){password.addEventListener('input',updatePasswordFeedback);password.addEventListener('keyup',event=>{const help=$('#authPasswordHelp');if(help&&event.getModifierState?.('CapsLock'))help.textContent='Caps Lock is on.';});}
  if(confirm)confirm.addEventListener('input',updatePasswordFeedback);
  updatePasswordFeedback();
}

function validateAuthForm(event){
  const form=event.currentTarget;
  updatePasswordFeedback();
  if(!form.checkValidity()){
    form.reportValidity();
    return false;
  }
  return true;
}

function setAuthMode(mode){
  const allowed=['signup','login','forgot','reset'];
  state.auth={...state.auth,mode:allowed.includes(mode)?mode:'signup',loading:false,error:'',message:'',actionUrl:''};
  render();
}
window.setAuthMode=setAuthMode;

function authError(payload,fallback){
  if(typeof payload?.detail==='string')return payload.detail;
  if(Array.isArray(payload?.detail)&&payload.detail[0]?.msg)return payload.detail[0].msg;
  return fallback;
}

async function submitSignup(event){
  event.preventDefault();
  if(!validateAuthForm(event))return;
  const name=$('#authName').value.trim(),email=$('#authEmail').value.trim();
  const password=$('#authPassword').value,confirm=$('#authConfirm').value;
  rememberAuthDraft('name',name);rememberAuthDraft('email',email);
  if(password!==confirm){state.auth={...state.auth,error:'Passwords do not match.',message:''};render();return;}
  state.auth={...state.auth,loading:true,error:'',message:''};render();
  try{
    const response=await fetch('/api/v1/auth/signup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,email,password})});
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(authError(payload,'Could not create account.'));
    state.user=payload.user;
    state.auth={...state.auth,mode:'signup',loading:false,error:'',message:payload.message||'Account created.',actionUrl:payload.action_url||''};
    updateNavUser();toast('Account created securely');render();
  }catch(error){state.auth={...state.auth,mode:'signup',loading:false,error:error.message||'Could not create account.',message:'',actionUrl:''};render();}
}
window.submitSignup=submitSignup;

async function submitLogin(event){
  event.preventDefault();
  if(!validateAuthForm(event))return;
  const email=$('#authEmail').value.trim(),password=$('#authPassword').value;
  rememberAuthDraft('email',email);
  state.auth={...state.auth,loading:true,error:'',message:''};render();
  try{
    const response=await fetch('/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password})});
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(authError(payload,'Could not sign in.'));
    state.user=payload.user;
    state.auth={...state.auth,mode:'login',loading:false,error:'',message:payload.message||'Signed in.',actionUrl:''};
    updateNavUser();toast('Signed in successfully');render();
  }catch(error){state.auth={...state.auth,mode:'login',loading:false,error:error.message||'Could not sign in.',message:'',actionUrl:''};render();}
}
window.submitLogin=submitLogin;

async function logoutAccount(){
  try{await fetch('/api/v1/auth/logout',{method:'POST'});}catch(_){}
  state.user=null;state.auth={...state.auth,mode:'login',loading:false,error:'',message:'You have been signed out.',actionUrl:'',resetToken:''};
  updateNavUser();render();toast('Signed out');
}
window.logoutAccount=logoutAccount;

async function resendVerification(){
  if(!state.user?.email)return;
  state.auth={...state.auth,loading:true,error:'',message:'',actionUrl:''};render();
  try{
    const response=await fetch('/api/v1/auth/resend-verification',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:state.user.email})});
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(authError(payload,'Could not prepare a verification link.'));
    state.auth={...state.auth,loading:false,error:'',message:payload.message,actionUrl:payload.action_url||''};
  }catch(error){state.auth={...state.auth,loading:false,error:error.message||'Could not prepare a verification link.',message:'',actionUrl:''};}
  render();
}
window.resendVerification=resendVerification;

async function submitForgotPassword(event){
  event.preventDefault();
  if(!validateAuthForm(event))return;
  const email=$('#authEmail').value.trim();
  rememberAuthDraft('email',email);
  state.auth={...state.auth,loading:true,error:'',message:'',actionUrl:''};render();
  try{
    const response=await fetch('/api/v1/auth/forgot-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email})});
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(authError(payload,'Could not prepare a password-reset link.'));
    state.auth={...state.auth,loading:false,error:'',message:payload.message,actionUrl:payload.action_url||''};
  }catch(error){state.auth={...state.auth,loading:false,error:error.message||'Could not prepare a password-reset link.',message:'',actionUrl:''};}
  render();
}
window.submitForgotPassword=submitForgotPassword;

async function submitPasswordReset(event){
  event.preventDefault();
  if(!validateAuthForm(event))return;
  const password=$('#authPassword').value,confirm=$('#authConfirm').value;
  if(password!==confirm){state.auth={...state.auth,error:'Passwords do not match.',message:''};render();return;}
  state.auth={...state.auth,loading:true,error:'',message:'',actionUrl:''};render();
  try{
    const response=await fetch('/api/v1/auth/reset-password',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:state.auth.resetToken,password})});
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(authError(payload,'Could not reset the password.'));
    state.user=null;
    state.auth={...state.auth,mode:'login',loading:false,error:'',message:payload.message||'Password reset successfully.',actionUrl:'',resetToken:''};
    updateNavUser();toast('Password reset successfully');
  }catch(error){state.auth={...state.auth,loading:false,error:error.message||'Could not reset the password.',message:''};}
  render();
}
window.submitPasswordReset=submitPasswordReset;

function startSocialLogin(provider){
  if(!['google','meta'].includes(provider)||!state.auth.providers[provider])return;
  location.href=`/api/v1/auth/oauth/${provider}/start`;
}
window.startSocialLogin=startSocialLogin;

function doHomeSearch(){
  const q=$('#homeSearch').value.trim();
  navigate('search',{search:{q,draft:q,cat:'All',sort:'Newest'}});
  loadLiveNews({q,category:'All',sort:'Newest'});
  loadSearchAssessment(q);
}
window.doHomeSearch=doHomeSearch;

function topicSearch(t){
  const q=t.replace(/^#/,'');
  navigate('search',{search:{q:t,draft:t,cat:'All',sort:'Newest'}});
  loadLiveNews({q,category:'All',sort:'Newest'});
  loadSearchAssessment(q);
  toast('Searching live news and fact checks for '+t);
}
window.topicSearch=topicSearch;

function applySearch(){
  const q=$('#searchInput').value.trim();
  state.search.q=q;
  state.search.draft=q;
  state.search.cat='All';
  state.search.sort='Newest';
  if(!q){
    state.searchRemote={query:'',loading:false,ids:[],bestCount:0,relatedCount:0,error:'',requestKey:''};
    state.searchAssessment={query:'',loading:false,result:null,error:'',requestKey:''};
    render();
    return;
  }
  render();
  loadLiveNews({q,category:'All',sort:'Newest'});
  loadSearchAssessment(q);
}
window.applySearch=applySearch;

function setFilter(key,val){
  state.search[key]=val;
  render();
  if(key==='cat') loadLiveNews({q:state.search.q.replace(/^#/,''),category:val});
}
window.setFilter=setFilter;

function openSearchAssessment(){
  const result=state.searchAssessment.result;
  if(!result){toast('The fact-check scan is still running.');return;}
  state.verificationHistory.unshift(result);
  state.verificationHistory=state.verificationHistory.slice(0,20);
  state.verification={loading:false,result,error:'',inputLabel:`Search · ${state.searchAssessment.query}`,inputType:result.input_type||'text',stage:'Completed'};
  navigate('verify-result');
}
window.openSearchAssessment=openSearchAssessment;

async function loadArticleSourceContext(id){
  const article=getArticle(id);
  if(!article?.isLive||!article.backendId)return;
  state.articleContext={articleId:id,loading:true,data:null,error:''};
  if(state.page==='article'&&state._articleId===id)render({id});
  try{
    const response=await fetch(`/api/v1/news/${encodeURIComponent(article.backendId)}/context`);
    const payload=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(payload.detail||'Source information is temporarily unavailable.');
    if(state.articleContext.articleId===id){
      state.articleContext={articleId:id,loading:false,data:payload,error:''};
    }
  }catch(error){
    if(state.articleContext.articleId===id){
      state.articleContext={articleId:id,loading:false,data:null,error:error.message||'Source information is temporarily unavailable.'};
    }
  }
  if(state.page==='article'&&state._articleId===id)render({id});
}
window.loadArticleSourceContext=loadArticleSourceContext;

function openArticle(id){
  if(state.page!=='article')state.articleReturnPage=state.page||'search';
  state._articleId=id;
  state.articleContext={articleId:id,loading:false,data:null,error:''};
  navigate('article',{id});
  loadArticleSourceContext(id);
}
window.openArticle=openArticle;

function openReportedArticle(index){
  const evidence=state.verification.result?.reported_by?.[index];
  if(!evidence){toast('This publisher report is no longer available in the evidence result.');return;}
  const mapped=mergeLiveArticles([evidence])[0];
  if(!mapped){toast('Could not prepare this publisher report.');return;}
  openArticle(mapped.id);
}
window.openReportedArticle=openReportedArticle;

function backFromArticle(){
  const target=state.articleReturnPage&&state.articleReturnPage!=='article'?state.articleReturnPage:'search';
  navigate(target);
}
window.backFromArticle=backFromArticle;

function verificationStartStage(inputType){
  const stages={
    text:'Extracting the main claim and preparing evidence searches',
    link:'Connecting to the public link and retrieving available content',
    image:'Validating the screenshot and starting multilingual OCR',
    video:'Uploading the video and preparing audio/frame analysis',
    article:'Loading the selected article and searching independent coverage',
  };
  return stages[inputType]||stages.text;
}

async function runVerification(url, options, inputLabel, inputType='text'){
  state.verification={loading:true,result:null,error:'',inputLabel,inputType,stage:verificationStartStage(inputType)};
  navigate('verify-loading');
  try{
    const response=await fetch(url,options);
    let payload={};
    try{payload=await response.json();}catch(_){payload={};}
    if(!response.ok) throw new Error(payload.detail||`Verification service returned ${response.status}`);
    state.verificationHistory.unshift(payload);
    state.verificationHistory=state.verificationHistory.slice(0,20);
    state.verification={loading:false,result:payload,error:'',inputLabel,inputType:payload.input_type||inputType,stage:'Completed'};
  }catch(error){
    state.verification={loading:false,result:null,error:error.message||'Verification failed.',inputLabel,inputType,stage:'Failed'};
  }
  navigate('verify-result');
}

async function runVerificationJob(text,inputLabel,inputType='text'){
  state.verification={loading:true,result:null,error:'',inputLabel,inputType,stage:'Submitting the verification job'};
  navigate('verify-loading');
  try{
    const createdResponse=await fetch('/api/v1/verify/jobs',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text})
    });
    const created=await createdResponse.json().catch(()=>({}));
    if(!createdResponse.ok||!created.id)throw new Error(created.detail||'Could not start verification job.');
    state.verification.stage=created.stage||verificationStartStage(inputType);
    if(state.page==='verify-loading')render();
    let job=null;
    for(let attempt=0;attempt<240;attempt++){
      await new Promise(resolve=>setTimeout(resolve,3000));
      const response=await fetch(`/api/v1/verify/jobs/${encodeURIComponent(created.id)}`);
      job=await response.json().catch(()=>({}));
      if(!response.ok)throw new Error(job.detail||'Could not read verification progress.');
      state.verification.stage=job.stage||'Verification is running';
      if(state.page==='verify-loading')render();
      if(job.status==='completed')break;
      if(job.status==='failed')throw new Error(job.error||'Verification failed.');
    }
    if(!job||job.status!=='completed'||!job.result){
      throw new Error('Verification is still taking too long. Retry with a shorter public video or paste its transcript.');
    }
    state.verificationHistory.unshift(job.result);
    state.verificationHistory=state.verificationHistory.slice(0,20);
    state.verification={loading:false,result:job.result,error:'',inputLabel,inputType:job.result.input_type||inputType,stage:'Completed'};
  }catch(error){
    state.verification={loading:false,result:null,error:error.message||'Verification failed.',inputLabel,inputType,stage:'Failed'};
  }
  navigate('verify-result');
}

function verifySubmittedText(value=''){
  const text=value || (($('#pasteInput')&&$('#pasteInput').value.trim())||'');
  if(text.length<3){toast('Paste a headline, claim, article text, or public URL first.');return;}
  const isLink=/^https?:\/\/\S+$/i.test(text);
  runVerificationJob(text,isLink?'Public link content and evidence check':'Submitted headline or claim',isLink?'link':'text');
}
window.verifySubmittedText=verifySubmittedText;
window.analyzePasted=verifySubmittedText;

function verifyArticle(id){
  const article=getArticle(id);
  if(!article){toast('Article is no longer available.');return;}
  if(article.backendId){
    runVerification(`/api/v1/verify/article/${encodeURIComponent(article.backendId)}`,{method:'POST'},`Live article · ${article.source}`,'article');
  }else{
    verifySubmittedText(`${article.headline}\n${article.description}`);
  }
}
window.verifyArticle=verifyArticle;

function verifyImageFile(file,claim=''){
  if(!file)return;
  if(!file.type.startsWith('image/')){toast('Please choose an image file.');return;}
  if(file.size>10*1024*1024){toast('Image must be 10 MB or smaller.');return;}
  const form=new FormData();
  form.append('image',file,file.name);
  if(claim.trim())form.append('claim',claim.trim());
  runVerification('/api/v1/verify/image',{method:'POST',body:form},`Screenshot · ${file.name}`,'image');
}

function verifyImageInput(input){
  const file=input.files&&input.files[0];
  const claim=($('#imageClaim')&&$('#imageClaim').value)||'';
  verifyImageFile(file,claim);
  input.value='';
}
window.verifyImageInput=verifyImageInput;

function handleImageDrop(event){
  event.preventDefault();
  event.currentTarget.classList.remove('drag');
  const file=event.dataTransfer?.files?.[0];
  const claim=($('#imageClaim')&&$('#imageClaim').value)||'';
  verifyImageFile(file,claim);
}
window.handleImageDrop=handleImageDrop;

function verifyVideoFile(file,claim=''){
  if(!file)return;
  const supported=/\.(mp4|webm|mov|mkv|mpeg|mpg)$/i.test(file.name||'')||String(file.type||'').startsWith('video/');
  if(!supported){toast('Choose an MP4, WebM, MOV, MKV, MPEG, or MPG video.');return;}
  if(file.size>50*1024*1024){toast('Video must be 50 MB or smaller.');return;}
  const form=new FormData();
  form.append('video',file,file.name);
  if(claim.trim())form.append('claim',claim.trim());
  runVerification('/api/v1/verify/video',{method:'POST',body:form},`Video · ${file.name}`,'video');
}

function verifyVideoInput(input){
  const file=input.files&&input.files[0];
  const claim=($('#videoClaim')&&$('#videoClaim').value)||'';
  verifyVideoFile(file,claim);
  input.value='';
}
window.verifyVideoInput=verifyVideoInput;

function handleVideoDrop(event){
  event.preventDefault();
  event.currentTarget.classList.remove('drag');
  const file=event.dataTransfer?.files?.[0];
  const claim=($('#videoClaim')&&$('#videoClaim').value)||'';
  verifyVideoFile(file,claim);
}
window.handleVideoDrop=handleVideoDrop;

function verifyAdditionalClaim(index){
  const claims=state.verification.result?.extracted_claims||[];
  const claim=claims[index];
  if(!claim){toast('That extracted claim is no longer available.');return;}
  verifySubmittedText(claim);
}
window.verifyAdditionalClaim=verifyAdditionalClaim;

function toggleMenu(){
  const menu=$('#navlinks');
  if(!menu)return;
  const open=menu.classList.toggle('open');
  const button=$('.hamburger');
  if(button)button.setAttribute('aria-expanded',String(open));
}
window.toggleMenu=toggleMenu;

/* ---------- boot ---------- */
render();
updateNavUser();
loadSystemHealth();
loadAuthProviders();
handleAuthReturn().then(()=>loadSession());
loadLiveNews();
loadRumours();
loadRedditFeed();
setInterval(()=>{
  if(document.visibilityState==='visible'){
    loadLiveNews();
    loadRumours();
    loadRedditFeed({group:state.reddit.group});
  }
},5*60*1000);


const currentPath=location.pathname;
let decodedPath=currentPath;
try{decodedPath=decodeURIComponent(currentPath)}catch{}
const adminRoute=decodedPath.match(/^\/admin-login\/([^/]+)\/?$/);
const findingRoute=decodedPath.match(/^\/finding\/([^/]+)\/?$/);
const onlineServiceRoute=decodedPath.match(/^\/online-service\/([^/]+)\/?$/);
const chattingRoute=decodedPath.match(/^\/login\/([^/]+)\/?$/);
const employeeRoute=adminRoute||findingRoute||onlineServiceRoute||chattingRoute;
const expectedUsername=employeeRoute?employeeRoute[1]:'';
// "legacy" keeps older /login/<username> links working for both Chatting
// employees and Administrators created by earlier versions.
const expectedRole=adminRoute?'admin':(findingRoute?'finding':(onlineServiceRoute?'online_service':(chattingRoute?'legacy':'')));

const superadminRoute=decodedPath==='/'||decodedPath==='/superadmin-login';
// A distinct sessionStorage key per employee link, plus a dedicated admin key.
// sessionStorage survives refresh but is not shared between browser tabs.
const sessionKey='xwallet_session_v5:'+ (employeeRoute?expectedRole+':'+expectedUsername.trim().toLowerCase():'superadmin');
let token=localStorage.getItem(sessionKey), me=null, activeCustomer=null, activeLastMessageId=0, activeRefreshInFlight=null, customers=[], readCursorByCustomer=new Map(), pending2FA=null, mediaObjectUrls=[], mediaPreviewCache=new Map(), mediaHydrationInFlight=new Set(), mediaUnavailable=new Set();
let presenceKey=localStorage.getItem(sessionKey+':presence')||('p_'+(crypto.randomUUID?crypto.randomUUID():Math.random().toString(36).slice(2)));
let tokenRefreshAt=Date.now(), tokenRefreshInFlight=null;
let savedMessagesGroupMode=false, savedMessagesGroupIds=[], savedMessagesGroupLoadPromise=null, savedMessagesGroupCache=null, savedMessagesGroupCacheKey='';localStorage.setItem(sessionKey+':presence',presenceKey);
let seenCustomerIds=new Set(), inboxInitialized=false, lastIncomingMessageIds=new Map(), notifications=[], soundEnabled=localStorage.getItem('xwallet_sound')!=='off', uiLanguage=localStorage.getItem('xwallet_language')||'zh', heartbeatTimer=null, staffCache=[];
const $=id=>document.getElementById(id);
if(expectedUsername){const routeBrand=expectedRole==='admin'?'X-WALLET ADMIN':(expectedRole==='finding'?'X-WALLET FINDING':(expectedRole==='online_service'?'X-WALLET ONLINE SERVICE':'X-WALLET CHATTING'));$('username').value=expectedUsername;$('username').readOnly=true;$('loginbrand').textContent=routeBrand;document.title=routeBrand;
 fetch('/api/login-brand/'+encodeURIComponent(expectedUsername)).then(r=>r.ok?r.json():null).then(info=>{if(info?.team_name&&['legacy','finding','online_service'].includes(expectedRole)){const brand='X-WALLET G '+String(info.team_name).trim().toUpperCase();$('loginbrand').textContent=brand;document.title=brand;}}).catch(()=>{});
}
else{$('loginbrand').textContent='X-WALLET CHAT SERVER';document.title='X-WALLET CHAT SERVER';}
if(superadminRoute){
 $('loginbrand').textContent='X-WALLET CHAT SERVER';
 document.querySelector('#login .muted').textContent='Super Administrator · Secure Server Login';
 // Do not let the browser reuse another employee's saved credentials on the root/admin login.
 $('username').value='';$('password').value='';
 $('username').readOnly=true;$('password').readOnly=true;
 const unlockLoginFields=()=>{$('username').readOnly=false;$('password').readOnly=false;};
 $('username').addEventListener('focus',unlockLoginFields,{once:true});
 $('password').addEventListener('focus',unlockLoginFields,{once:true});
 // Clear any delayed browser password-manager autofill.
 setTimeout(()=>{if(superadminRoute){$('username').value='';$('password').value='';}},250);
}

const apiButtonPending = new WeakMap();
let forcedLogoutShown=false;
let adminExpiryTimer=null;
function scheduleAdminExpiryLogout(){
 if(adminExpiryTimer)clearTimeout(adminExpiryTimer);
 if(me?.role!=='admin'||!me?.expires_at)return;
 const ms=new Date(me.expires_at).getTime()-Date.now();
 if(!Number.isFinite(ms))return;
 adminExpiryTimer=setTimeout(async()=>{
  if(Date.now()<new Date(me.expires_at).getTime()){scheduleAdminExpiryLogout();return;}
  try{await api('/me');scheduleAdminExpiryLogout();}
  catch(e){handleForcedLogout('expired');}
 },Math.max(0,Math.min(ms,2147483000)));
}
function handleForcedLogout(reason){
 if(forcedLogoutShown)return;
 forcedLogoutShown=true;
 const oldToken=token;
 token='';
 if(localStorage.getItem(sessionKey)===oldToken)localStorage.removeItem(sessionKey);
 if(heartbeatTimer)clearInterval(heartbeatTimer);
 const message=reason==='other-device'
  ? 'Your account is now signed in on another device. This session has been signed out.'
  : (reason==='expired'?'管理员账号有效期已结束，系统已强制退出。请联系超级管理员恢复账号。':'Your account is currently disabled. Please contact your administrator.');
 showModal('Session ended',message,true);
 $('modal-cancel').classList.add('hidden');
 $('modal-confirm').classList.remove('hidden');
 $('modal-confirm').textContent='Return to login';
 $('modal-confirm').onclick=()=>{location.reload()};
}
async function refreshSessionIfNeeded(force=false){
 if(!token)return;
 if(!force&&Date.now()-tokenRefreshAt<25*60*1000)return;
 if(tokenRefreshInFlight)return tokenRefreshInFlight;
 tokenRefreshInFlight=(async()=>{
  const response=await fetch('/api/auth/refresh',{method:'POST',headers:{Authorization:'Bearer '+token,'X-Session-Key':presenceKey}});
  const raw=await response.text();let data={};try{data=raw?JSON.parse(raw):{}}catch{}
  if(!response.ok){
   const detail=String(data.detail||'');
   if(/another device/i.test(detail))handleForcedLogout('other-device');
   else if(/管理员账号登录有效期已结束|管理员账号登录有效期/i.test(detail))handleForcedLogout('expired');
   else if(/account disabled/i.test(detail))handleForcedLogout('disabled');
   else {token=null;localStorage.removeItem(sessionKey);localStorage.removeItem(sessionKey+':presence');location.reload();}
   throw Error(detail||'Your session has expired. Please sign in again.');
  }
  if(data.token){token=data.token;localStorage.setItem(sessionKey,token);tokenRefreshAt=Date.now();}
 })().finally(()=>{tokenRefreshInFlight=null;});
 return tokenRefreshInFlight;
}
async function api(path,opts={}){
 const method=(opts.method||'GET').toUpperCase(); let r;
 const activeButton=document.activeElement?.tagName==='BUTTON'?document.activeElement:null;
 if(activeButton){
  const count=(apiButtonPending.get(activeButton)||0)+1;apiButtonPending.set(activeButton,count);
  activeButton.classList.add('api-pending');activeButton.setAttribute('aria-busy','true');
 }
 try {
  if(token&&!path.startsWith('/auth/login')&&!path.startsWith('/auth/2fa/verify')&&!path.startsWith('/auth/refresh'))await refreshSessionIfNeeded();
  try { r=await fetch('/api'+path,{...opts,headers:{...(opts.body instanceof FormData?{}:{'Content-Type':'application/json'}),...(token?{Authorization:'Bearer '+token}:{}), 'X-Session-Key':presenceKey,...(opts.headers||{})}}); }
  catch(e){ throw Error(`网络连接失败：${method} /api${path}。请检查服务是否正常运行。${e.message||''}`); }
  const raw=await r.text(); let d={}; try{d=raw?JSON.parse(raw):{};}catch{d={raw};}
  if(!r.ok){
   let detail=d.detail??d.message??d.raw??r.statusText??'Unknown error';if(typeof detail!=='string')detail=JSON.stringify(detail);
   if(r.status===403&&token&&/XWALLET_PLAN_UPGRADE:/.test(detail)){
    showQuotaUpgradeModal('feature',0,0);
    throw Error('当前套餐不包含此功能，请升级套餐后使用。');
   }
   if((r.status===401||r.status===403)&&token&&/another device/i.test(detail)){
    handleForcedLogout('other-device');
    throw Error('Your account is now signed in on another device.');
   }
   if((r.status===401||r.status===403)&&token&&/account is currently disabled|account disabled|管理员账号登录有效期已结束|管理员账号登录有效期/i.test(detail)){
    handleForcedLogout(/管理员账号登录有效期已结束|管理员账号登录有效期/i.test(detail)?'expired':'disabled');
    throw Error(/管理员账号登录有效期已结束|管理员账号登录有效期/i.test(detail)?'管理员账号登录有效期已结束，请联系超级管理员恢复账号。':'Your account is currently disabled. Please contact your administrator.');
   }
   if(r.status===401&&token){token='';localStorage.removeItem(sessionKey);throw Error('Your session has expired. Please sign in again.');}
   throw Error(`${method} /api${path} [HTTP ${r.status}]: ${detail}`);
  }
  return d;
 } finally {
  if(activeButton){const count=Math.max(0,(apiButtonPending.get(activeButton)||1)-1);if(count){apiButtonPending.set(activeButton,count)}else{apiButtonPending.delete(activeButton);activeButton.classList.remove('api-pending');activeButton.removeAttribute('aria-busy')}}
 }
}
function setAdminStatus(){const el=$('adminstatus');if(el)el.classList.add('hidden');}

async function login(){try{
 const d=await api('/auth/login',{method:'POST',body:JSON.stringify({username:$('username').value,password:$('password').value,expected_role:superadminRoute?'superadmin':(expectedRole||''),expected_username:expectedUsername||''})});
 if(d.requires_2fa){pending2FA=d.challenge_token;$('twofa-step').style.display='block';$('login-2fa-code').focus();$('loginerr').textContent='请输入 Google Authenticator 当前显示的 6 位验证码。';return;}
 token=d.token;tokenRefreshAt=Date.now();localStorage.setItem(sessionKey,token);if(d.session_key){presenceKey=d.session_key;localStorage.setItem(sessionKey+':presence',presenceKey)}await init();
 }catch(e){$('loginerr').textContent=e.message}}
async function verifyLogin2FA(){try{
 if(!pending2FA)return;
 const d=await api('/auth/2fa/verify',{method:'POST',body:JSON.stringify({challenge_token:pending2FA,code:$('login-2fa-code').value.trim()})});
 pending2FA=null;token=d.token;tokenRefreshAt=Date.now();localStorage.setItem(sessionKey,token);if(d.session_key){presenceKey=d.session_key;localStorage.setItem(sessionKey+':presence',presenceKey)}await init();
 }catch(e){$('loginerr').textContent=e.message}}
async function init(){try{
 me=await api('/me');
 scheduleAdminExpiryLogout();
 const businessLabelInput=$('profile-business-label');
 if(businessLabelInput)businessLabelInput.disabled=!['superadmin','admin'].includes(me.role);
 if(expectedUsername && me.username.toLowerCase()!==expectedUsername.toLowerCase()) throw Error('此登录链接仅属于员工 '+expectedUsername+'，当前会话不匹配，请重新登录。');
 if(expectedRole==='admin' && me.role!=='admin') throw Error('此登录链接仅适用于 Administrator 管理员账号。');
  if(expectedRole==='finding' && me.role!=='finding') throw Error('此登录链接仅适用于 Finding 员工账号。');
   if(expectedRole==='online_service' && me.role!=='online_service') throw Error('此登录链接仅适用于 Online Service 客服账号。');
  if(expectedRole==='legacy' && !['admin','chatting','employee'].includes(me.role)) throw Error('此旧版登录链接仅适用于管理员或 Chatting 员工账号。');
 if(superadminRoute && me.role!=='superadmin') throw Error('此入口仅允许超级管理员登录。请使用超级管理员账号。');
 $('login').classList.add('hidden');$('app').classList.remove('hidden');
 const isAdmin=['superadmin','admin'].includes(me.role), isFinding=me.role==='finding'; const adminRoleOption=$('newrole')?.querySelector('option[value=admin]'); if(adminRoleOption){const canCreateAdmin=me.role==='superadmin'||hasPermission('users.create_admin');adminRoleOption.hidden=false;adminRoleOption.disabled=!canCreateAdmin;adminRoleOption.textContent=canCreateAdmin?'Administrator':'Administrator（需超级管理员授权）';} updateNewRolePermissions();
 $('who').textContent=`${roleLabel(me.role)} · User ID: ${me.public_id||'------'}`;
 $('userpill').innerHTML=`<span>User ID: ${esc(me.public_id||'------')}</span><span>${roleLabel(me.role)}</span>`;
 $('adminnav').classList.toggle('hidden',!isAdmin);

 $('who').classList.toggle('hidden',!isAdmin);
 $('securitybtn').classList.toggle('hidden',!isAdmin); if(isAdmin){$('offline-alert-card')?.classList.remove('hidden');$('attendance-bot-card')?.classList.remove('hidden');if(me.role!=='superadmin')$('upgrade-contact-card')?.classList.add('hidden');const teamCard=$('teamname')?.closest('.card');if(teamCard&&!hasPermission('teams.manage'))teamCard.classList.add('permission-hidden');const teamSelect=$('newteam');if(teamSelect){teamSelect.classList.remove('permission-hidden');teamSelect.disabled=!['teams.manage','users.manage_team'].some(hasPermission);}const tgCard=$('phone')?.closest('.card');if(tgCard&&!hasPermission('telegram.connect'))tgCard.classList.add('permission-hidden');const staffCard=$('staff-monitor-rows')?.closest('.card');if(staffCard&&!hasPermission('stats.view'))staffCard.classList.add('permission-hidden');const userCard=$('users')?.closest('.card');if(userCard&&!['users.create_employee','users.create_admin','users.manage_status','users.delete','users.reset_password','users.manage_team','users.manage_2fa'].some(hasPermission))userCard.classList.add('permission-hidden');const accountCard=$('accounts')?.closest('.card');if(accountCard&&!['telegram.connect','telegram.sync','customers.assign'].some(hasPermission))accountCard.classList.add('permission-hidden');const customerCard=$('customers')?.closest('.card');if(customerCard&&!['customers.assign','telegram.sync'].some(hasPermission))customerCard.classList.add('permission-hidden');const createCard=$('newuser')?.closest('.card');if(createCard&&!['users.create_employee','users.create_admin'].some(hasPermission))createCard.classList.add('permission-hidden');}$('notify-toggle').classList.toggle('hidden',isAdmin);$('sound-toggle').classList.toggle('hidden',isAdmin);$('sound-toggle').title=soundEnabled?'Sound on':'Sound off';$('sound-toggle').setAttribute('aria-label',$('sound-toggle').title);$('sound-toggle').style.opacity=soundEnabled?'1':'.5';
 const teamBrand=me.team_name?'X-WALLET G '+String(me.team_name).trim().toUpperCase():'';
 const appBrand=me.role==='superadmin'?'X-WALLET CHAT SERVER':(me.role==='admin'?'X-WALLET ADMIN':(teamBrand|| (me.role==='finding'?'X-WALLET FINDING':(me.role==='online_service'?'X-WALLET ONLINE SERVICE':'X-WALLET CHATTING'))));
 $('brandname').textContent=appBrand;
 $('loginbrand').textContent=appBrand;
 document.title=appBrand;
 show('inbox');await renderInbox();
 startPresenceHeartbeat();
 if(!window.assignmentNotificationTimer){pollAssignmentNotifications();window.assignmentNotificationTimer=setInterval(()=>{if(token)pollAssignmentNotifications()},4000);}
 if(!window.inboxRefreshTimer)window.inboxRefreshTimer=setInterval(()=>{if(token&&!document.hidden)renderInbox()},2500);
 if(!window.staffRefreshTimer&&isAdmin)window.staffRefreshTimer=setInterval(()=>{if(token&&!document.hidden&&$('admin')&&!$('admin').classList.contains('hidden'))loadStaffMonitor()},25000);
 }catch(e){$('loginerr').textContent=e.message;localStorage.removeItem(sessionKey);localStorage.removeItem(sessionKey+':presence');token=null;me=null;$('password').value='';if(superadminRoute)$('username').value='';}}
async function logout(){try{if(token)await api('/presence/logout',{method:'POST'})}catch(e){}if(heartbeatTimer)clearInterval(heartbeatTimer);localStorage.removeItem(sessionKey);localStorage.removeItem(sessionKey+':presence');token=null;me=null;$('password').value='';if(superadminRoute)$('username').value='';location.reload()}
function show(id){const isAdmin=me&&['superadmin','admin'].includes(me.role);if(id==='admin'&&!isAdmin)id='inbox';['inbox','admin'].forEach(x=>{const el=$(x);if(el)el.classList.toggle('hidden',x!==id)});if(id==='admin')loadAdmin();if(id==='inbox')renderInbox()}
let inboxRefreshInFlight=null;
let inboxEmployeeOptionsLoaded=false;
let inboxAccountOptionsLoaded=false;
async function ensureInboxEmployeeFilter(){
 const el=$('inbox-employee-filter');
 if(!el)return;
 const isAdmin=me&&['superadmin','admin'].includes(me.role);
 el.classList.toggle('hidden',!isAdmin);
 if(!isAdmin||inboxEmployeeOptionsLoaded)return;
 try{
  const users=await api('/admin/users');
  const eligible=(users||[]).filter(u=>u.active&&!u.deleted&&['employee','chatting','finding','online_service'].includes(u.role));
  const previous=el.value;
  el.innerHTML='<option value="">选择员工账号</option>'+eligible.map(u=>`<option value="${u.id}">${esc(u.username)} · User ID ${esc(u.public_id||'------')}</option>`).join('');
  if(previous&&eligible.some(u=>String(u.id)===previous))el.value=previous;
  inboxEmployeeOptionsLoaded=true;
 }catch(err){console.warn('Unable to load inbox employee selector:',err.message)}
}
async function ensureInboxAccountFilter(){
 const el=$('inbox-account-filter');
 if(!el)return;
 const isEmployee=me&&!['superadmin','admin'].includes(me.role);
 el.classList.toggle('hidden',!isEmployee);
 if(!isEmployee)return;
 try{
  const accounts=await api('/my/telegram-accounts');
  const previous=el.value;
  el.innerHTML='<option value="">全部账号</option>'+(accounts||[]).map(a=>`<option value="${a.id}">${esc(a.label||'Telegram account')} · ${esc(a.phone_masked||'')}</option>`).join('');
  if(previous&&(accounts||[]).some(a=>String(a.id)===previous))el.value=previous;
  else el.value='';
  inboxAccountOptionsLoaded=true;
 }catch(err){console.warn('Unable to load assigned Telegram accounts:',err.message)}
}
let topTelegramAccountOptionsLoaded=false;
async function ensureTopTelegramAccountSelector(){
 const el=$('top-telegram-account');if(!el)return;
 const isAdmin=me&&['superadmin','admin'].includes(me.role);
 el.classList.toggle('hidden',!isAdmin);
 if(!isAdmin)return;
 try{
  const accounts=await api('/admin/telegram/accounts');
  const previous=el.value;
  const active=(accounts||[]).filter(a=>!a.deleted&&a.status!=='deleted');
  el.innerHTML='<option value="">全部 Telegram 账号</option>'+active.map(a=>`<option value="${a.id}">${esc(a.label||a.phone||('Telegram '+a.id))}${a.assigned_user_name?' · '+esc(a.assigned_user_name):''}</option>`).join('');
  if(previous&&active.some(a=>String(a.id)===previous))el.value=previous;
  topTelegramAccountOptionsLoaded=true;
 }catch(err){console.warn('Unable to load top Telegram account selector:',err.message)}
}
function changeTopTelegramAccount(accountId){
 const employeeSelect=$('inbox-employee-filter');
 if(me&&me.role==='superadmin'&&!employeeSelect?.value){
  showModal('请先选择员工账号','超级管理员需要先在聊天工作台选择员工，再筛选该员工绑定的 Telegram 账号。',true);
  $('top-telegram-account').value='';
  return;
 }
 resetInboxSelection();renderInbox();
}
function inboxApiUrl(filter){
 const employeeId=$('inbox-employee-filter')?.value||'';
 const accountId=(me&&['superadmin','admin'].includes(me.role)?$('top-telegram-account')?.value:$('inbox-account-filter')?.value)||'';
 return '/inbox?filter='+encodeURIComponent(filter)+(employeeId?'&employee_id='+encodeURIComponent(employeeId):'')+(accountId?'&account_id='+encodeURIComponent(accountId):'');
}
function resetInboxSelection(){
 activeCustomer=null;
 activeLastMessageId=0;
 savedMessagesGroupMode=false;
 $('chathead').textContent='选择一个客户';
 $('messages').innerHTML='';
 $('tags').innerHTML='';
}
function changeInboxEmployee(employeeId){resetInboxSelection();renderInbox()}
function changeInboxAccount(accountId){resetInboxSelection();renderInbox()}
async function renderInbox(){
 if(inboxRefreshInFlight)return inboxRefreshInFlight;
 inboxRefreshInFlight=(async()=>{try{
  await ensureInboxEmployeeFilter();
  await ensureInboxAccountFilter();
   await ensureTopTelegramAccountSelector();
  let f=$('filter').value;
  const allIncoming=await api(inboxApiUrl('all'));
  let hasNewCustomerMessage=false;
  if(inboxInitialized){
   for(const item of allIncoming){
    const cid=Number(item.id), latestId=Number(item.last_message_id||0);
    const previousId=lastIncomingMessageIds.get(cid);
    if(previousId!==undefined && latestId>previousId && item.last_message_direction==='in'){
     hasNewCustomerMessage=true;
    }
   }
  }
  for(const item of allIncoming){
   const cid=Number(item.id), latestId=Number(item.last_message_id||0);
   if(!lastIncomingMessageIds.has(cid)||latestId>Number(lastIncomingMessageIds.get(cid)||0))lastIncomingMessageIds.set(cid,latestId);
  }
  if(hasNewCustomerMessage&&soundEnabled)playCustomerMessageAlert();
  seenCustomerIds=new Set(allIncoming.map(c=>Number(c.id)));inboxInitialized=true;
  const incoming=f==='all'?allIncoming:await api(inboxApiUrl(f));
  savedMessagesGroupIds=allIncoming.filter(c=>c.is_saved_messages).map(c=>Number(c.id));
  customers=incoming.filter(c=>!c.is_saved_messages);
  // Ignore stale inbox responses that started before the employee opened a chat.
  // Keep the red badge cleared until a genuinely newer message arrives.
  for(const item of customers){
   const readCursor=readCursorByCustomer.get(Number(item.id));
   if(readCursor!==undefined){
    if(Number(item.last_message_id||0)<=readCursor){
     item.unread=0;item.manual_unread=false;
    }else{
     readCursorByCustomer.delete(Number(item.id));
    }
   }
  }
  if(activeCustomer&&!savedMessagesGroupMode){
   const activeMeta=allIncoming.find(c=>Number(c.id)===Number(activeCustomer));
   if(activeMeta&&Number(activeMeta.last_message_id||0)>activeLastMessageId)refreshActiveConversation(Number(activeMeta.last_message_id));
   else refreshActiveReadReceipts(Number(activeCustomer)).catch(e=>console.warn('Read receipt refresh failed:',e.message));
  }
  let q=$('search').value.toLowerCase();
  customers=customers.filter(c=>(c.alias+' '+c.id).toLowerCase().includes(q));
  const rows=customers.map(c=>`<div class="item inbox-customer-item ${c.is_pinned?'is-pinned':''} ${c.manual_unread?'is-manual-unread':''} ${Number(activeCustomer)===Number(c.id)?'is-selected':''}" data-customer-id="${c.id}" oncontextmenu="openCustomerContextMenu(event,${c.id});return false" onclick="openCustomer(${c.id})"><div class="inbox-item-head" style="display:flex;align-items:center;gap:9px"><img id="inbox-avatar-${c.id}" class="customer-avatar inbox-avatar" src="/static/logos/telegram.svg" alt="" onclick="openCustomerAvatar(event,${c.id})"><div style="min-width:0;flex:1"><b>${esc(c.alias)}${c.profile_marked?' ✓':''}</b><span style="display:flex;align-items:center;gap:6px">${c.business_label?`<span class="business-label-badge">${esc(c.business_label)}</span>`:''}${Number(c.unread||0)>0?`<span class="inbox-unread-badge" title="${Number(c.unread)} 条未读消息">${Number(c.unread)>99?'99+':Number(c.unread)}</span>`:''}</span></div></div><div class="muted">${esc(c.last_message||'')}</div>${c.last_message_direction==='in'?`<div class="inbox-sender-line"><span>来自</span><span class="sender-name">${esc(c.last_message_sender||'Customer')}</span>${Number(c.unread||0)>0?`<span>· ${Number(c.unread)} 条新消息</span>`:''}</div>`:''}</div>`);
  if(savedMessagesGroupIds.length&&(!q||'saved messages telegram 收藏夹'.includes(q))){
   const latest=allIncoming.filter(c=>c.is_saved_messages).sort((a,b)=>String(b.last_message_at||'').localeCompare(String(a.last_message_at||'')))[0];
   rows.unshift(`<div class="item" onclick="openSavedMessagesGroup()"><div style="display:flex;align-items:center;justify-content:space-between;gap:8px"><b>⭐ Saved Messages</b><span class="business-label-badge">Telegram 收藏夹</span></div><div class="muted">${esc(latest?.last_message||'Telegram Saved Messages')}</div></div>`);
  }
  $('inboxlist').innerHTML=rows.join('')||(me?.role==='online_service'?'<p class="muted">等待 Telegram 客户消息…</p>':'<p class="muted">暂无已分配客户</p>');
  hydrateInboxAvatars(customers).catch(e=>console.warn('Inbox avatar hydration failed:',e));
 }catch(e){if(!/HTTP 502|HTTP 503|HTTP 504/.test(e.message||''))showModal('操作失败',e.message,true);console.warn('Inbox refresh failed:',e.message)}finally{inboxRefreshInFlight=null;}})();
 return inboxRefreshInFlight;
}
const inboxAvatarUrls=new Map();
async function hydrateInboxAvatars(rows){
 const jobs=(rows||[]).filter(c=>c.id).slice(0,120);
 for(let start=0;start<jobs.length;start+=8){
  await Promise.all(jobs.slice(start,start+8).map(async c=>{
   try{
    const key=String(c.id);let url=inboxAvatarUrls.get(key);
    if(!url){
     const r=await fetch('/api/customers/'+c.id+'/avatar',{headers:{Authorization:'Bearer '+token},cache:'no-store'});
     if(!r.ok)return;
     const blob=await r.blob();if(!blob.type.startsWith('image/'))return;
     url=URL.createObjectURL(blob);inboxAvatarUrls.set(key,url);
    }
    const img=$('inbox-avatar-'+c.id);if(img&&img.src!==url)img.src=url;
   }catch(e){/* avatar is optional; keep Telegram placeholder */}
  }));
 }
}
async function openCustomerAvatar(event,cid){
 event?.stopPropagation?.();
 try{
  let url=inboxAvatarUrls.get(String(cid));
  if(!url){
   const r=await fetch('/api/customers/'+cid+'/avatar',{headers:{Authorization:'Bearer '+token},cache:'no-store'});
   if(!r.ok)throw Error('Avatar is not available');
   url=URL.createObjectURL(await r.blob());inboxAvatarUrls.set(String(cid),url);
  }
  let layer=document.getElementById('customer-avatar-lightbox');
  if(!layer){layer=document.createElement('div');layer.id='customer-avatar-lightbox';layer.style.cssText='position:fixed;inset:0;z-index:100000;background:rgba(0,0,0,.82);display:flex;align-items:center;justify-content:center;padding:24px';layer.innerHTML='<button aria-label="Close" style="position:absolute;right:28px;top:22px;font-size:28px;background:transparent;border:0;color:white;cursor:pointer" onclick="document.getElementById(\'customer-avatar-lightbox\').remove()">×</button><img style="max-width:min(88vw,720px);max-height:86vh;object-fit:contain;border-radius:12px;box-shadow:0 12px 50px #000">';layer.addEventListener('click',e=>{if(e.target===layer)layer.remove()});document.body.appendChild(layer);}
  layer.querySelector('img').src=url;
 }catch(e){showModal('Avatar unavailable',e.message,true);}
}
async function openSavedMessagesGroup(){
  const ids=[...new Set(savedMessagesGroupIds.map(Number).filter(Number.isFinite))];
  if(!ids.length)return showModal('Telegram 收藏夹','当前没有分配给你的 Telegram 账号收藏夹。',true);
  const groupKey=ids.slice().sort((a,b)=>a-b).join(',');
  // Repeated clicks reuse the active request for the same account group.
  if(savedMessagesGroupLoadPromise&&savedMessagesGroupCacheKey===groupKey)return savedMessagesGroupLoadPromise;
  const loadId=++activeMessageLoad;
  savedMessagesGroupMode=true;
  activeCustomer=ids[0];activeLastMessageId=0;
  $('chathead').innerHTML='<b>⭐ Saved Messages</b><span class="business-label-badge">合并显示 '+ids.length+' 个已分配账号</span>';
  $('compose').placeholder='Saved Messages：输入内容将保存到第一个已分配账号的收藏夹';
  if(savedMessagesGroupCache&&savedMessagesGroupCacheKey===groupKey){
   $('messages').innerHTML='';
   await renderMessageList(savedMessagesGroupCache);
   activeLastMessageId=savedMessagesGroupCache.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
   return;
  }
  $('messages').innerHTML='<div class="muted" style="padding:12px">正在加载 Telegram 收藏夹…</div>';
  savedMessagesGroupCacheKey=groupKey;
  const task=(async()=>{
   try{
    // Exactly one messages request per assigned Telegram account per page session.
    const batches=await Promise.all(ids.map(async id=>{
     try{return await api('/customers/'+id+'/messages?limit=500');}
     catch(e){console.warn('Saved Messages load failed',id,e.message);return [];}
    }));
    if(loadId!==activeMessageLoad||!savedMessagesGroupMode)return;
    const unique=new Map();
    for(const message of batches.flat()){
     const key=String(message.source_account_id||'')+':'+String(message.id);
     if(!unique.has(key))unique.set(key,message);
    }
    const merged=[...unique.values()].sort((a,b)=>new Date(a.sent_at||0)-new Date(b.sent_at||0));
    savedMessagesGroupCache=merged;
    await renderMessageList(merged);
    activeLastMessageId=merged.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
   }catch(e){
    if(loadId===activeMessageLoad)$('messages').innerHTML='<div class="muted" style="padding:12px">收藏夹加载失败：'+esc(e.message)+'</div>';
   }finally{
    if(savedMessagesGroupLoadPromise===task)savedMessagesGroupLoadPromise=null;
   }
  })();
  savedMessagesGroupLoadPromise=task;
  return task;
}
function renderTelegramText(raw, sourceAccountId=null, internalChat=false){
 const text=String(raw??'');
 const pattern=/(https?:\/\/(?:t\.me|telegram\.me)\/[^\s<>"']+|(?:t\.me|telegram\.me)\/[^\s<>"']+|@[A-Za-z][A-Za-z0-9_]{3,})/gi;
 let out='',last=0,match;
 while((match=pattern.exec(text))){
  out+=esc(text.slice(last,match.index));
  let token=match[0],trailing='';
  while(/[),.!?;:]$/.test(token)){trailing=token.slice(-1)+trailing;token=token.slice(0,-1);}
  let username='';
  if(token.startsWith('@')) username=token.slice(1);
  else {try{const u=new URL(token.startsWith('http')?token:'https://'+token);if(['t.me','telegram.me'].includes(u.hostname.toLowerCase()))username=u.pathname.split('/').filter(Boolean)[0]||'';}catch{}}
  if(internalChat&&sourceAccountId&&username&&!['joinchat','addstickers','share','proxy','socks'].includes(username.toLowerCase())){
   out+=`<a href="#" onclick="openTelegramUserInWorkspace(event,${Number(sourceAccountId)},'${esc(username)}')" style="color:#8fc5ff;text-decoration:underline">${esc(token)}</a>${esc(trailing)}`;
  }else{
   let href=token.startsWith('@')?'https://t.me/'+token.slice(1):(token.startsWith('http')?token:'https://'+token);
   out+=`<a href="${esc(href)}" target="_blank" rel="noopener noreferrer" style="color:#8fc5ff;text-decoration:underline">${esc(token)}</a>${esc(trailing)}`;
  }
  last=match.index+match[0].length;
 }
 out+=esc(text.slice(last));
 return out;
}
async function openTelegramUserInWorkspace(event, accountId, username){
 event?.preventDefault?.();
 try{
  const result=await api('/telegram/open-user',{method:'POST',body:JSON.stringify({account_id:Number(accountId),username:String(username||'')})});
  const id=Number(result.customer_id);
  if(!customers.some(c=>Number(c.id)===id))customers.unshift({id,alias:result.alias||result.username});
  await openCustomer(id);
  const compose=$('compose');if(compose)compose.focus();
  renderInbox().catch(e=>console.warn('Inbox refresh after opening Telegram user failed:',e.message));
 }catch(e){showModal('无法打开 Telegram 客户',e.message,true);}
}
async function refreshActiveReadReceipts(customerId){
 const rows=await api('/customers/'+customerId+'/read-receipts');
 for(const row of rows||[]){
  const bubble=document.querySelector('.bubble[data-message-id="'+Number(row.id)+'"]');
  const checks=bubble?.querySelector('.telegram-read-checks');
  if(checks){checks.textContent=row.read?'✓✓':'✓';checks.title=row.read?'Read by recipient':'Sent';}
 }
}
async function renderMessageList(ms){
 $('messages').innerHTML=ms.map(m=>`<div class="bubble ${m.direction==='out'?'out':''}" data-message-id="${m.id}"><div style="white-space:pre-wrap;overflow-wrap:anywhere">${renderTelegramText(m.text||'',m.source_account_id,true)}</div><div id="media-${m.id}"></div><small class="muted">${formatMyanmar(m.sent_at)} · ${esc(m.sender||'')}${m.direction==='out'?` <span class="telegram-read-checks" title="${m.read_by_recipient?'Read by recipient':'Sent'}">${m.read_by_recipient?'✓✓':'✓'}</span>`:''}</small>${m.direction==='out'?'<div class="chat-tools"><button class="chat-action-pill" onclick="forwardMessage('+m.id+')">↗ Forward</button><button class="chat-action-pill" onclick="deleteMessageForMe('+m.id+')">Delete for me</button><button class="chat-action-pill" onclick="deleteMessageForEveryone('+m.id+')">Delete for everyone</button></div>':''}</div>`).join('');
 $('messages').scrollTop=$('messages').scrollHeight;
 // Reuse media object URLs across customer clicks; never re-download the same file
 // merely because the text conversation was re-rendered.
 hydrateMessageMedia(ms).catch(e=>console.warn('background media hydration failed',e));
}
async function refreshActiveConversationAfterDelete(){
 const customerId=activeCustomer;if(!customerId)return;
 const ms=await api('/customers/'+customerId+'/messages');
 await writeCustomerMessageCache(customerId,ms);
 if(Number(activeCustomer)===Number(customerId)){
  await renderMessageList(ms);
  activeLastMessageId=ms.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
 }
 await renderInbox();
}
async function deleteMessageForMe(messageId){
 if(!await askCenteredConfirm('Delete for me','Delete this message only from your account? Other employees and the Telegram chat will not be affected.'))return;
 try{await api('/messages/'+messageId+'/delete-for-me',{method:'POST'});await refreshActiveConversationAfterDelete();}
 catch(e){showModal('Delete failed',e.message,true);}
}
async function deleteMessageForEveryone(messageId){
 if(!await askCenteredConfirm('Delete for everyone','Delete this message for everyone in the Telegram chat? This action cannot be undone.'))return;
 try{await api('/messages/'+messageId+'/delete-for-everyone',{method:'DELETE'});await refreshActiveConversationAfterDelete();}
 catch(e){showModal('Delete for everyone failed',e.message,true);}
}
function applyMediaUnavailable(msg){
 const target=$('media-'+msg.id);if(!target)return;
 target.innerHTML='<div class="muted" style="padding:6px 0">附件暂不可用：Telegram 原始媒体无法取回，或文件未保存在 Railway 持久化存储中。</div>';
}
function openMessageMedia(messageId,kind){
 const url=mediaPreviewCache.get(String(messageId));if(!url)return;
 let layer=document.getElementById('message-media-lightbox');
 if(!layer){
  layer=document.createElement('div');layer.id='message-media-lightbox';
  layer.innerHTML='<button id="message-media-lightbox-close" type="button" aria-label="Close" onclick="closeMessageMedia()">×</button><div id="message-media-lightbox-content"></div>';
  layer.addEventListener('click',event=>{if(event.target===layer)closeMessageMedia()});
  document.body.appendChild(layer);
 }
 const content=layer.querySelector('#message-media-lightbox-content');content.innerHTML='';
 if(kind==='image'){
  const img=document.createElement('img');img.src=url;img.alt='Telegram photo';content.appendChild(img);
 }else if(kind==='video'){
  const video=document.createElement('video');video.src=url;video.controls=true;video.autoplay=true;video.playsInline=true;video.preload='auto';content.appendChild(video);
  const play=video.play();if(play&&play.catch)play.catch(()=>{});
 }
 layer.classList.add('visible');
}
function closeMessageMedia(){const layer=document.getElementById('message-media-lightbox');if(!layer)return;const video=layer.querySelector('video');if(video){video.pause();video.removeAttribute('src');video.load();}layer.classList.remove('visible');}
document.addEventListener('keydown',event=>{if(event.key==='Escape')closeMessageMedia()});
function applyMediaPreview(msg,url){
 const target=$('media-'+msg.id);if(!target)return;
 if(msg.media_kind==='image')target.innerHTML=`<img class="media-preview media-preview-clickable" src="${url}" alt="Telegram photo" loading="lazy" role="button" tabindex="0" title="Click to view full size" onclick="openMessageMedia(${msg.id},'image')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openMessageMedia(${msg.id},'image')}">`;
 else if(msg.media_kind==='video')target.innerHTML=`<div class="media-preview-video-wrap"><video class="media-preview" src="${url}" controls playsinline preload="metadata" title="Click to open video" onclick="openMessageMedia(${msg.id},'video')"></video><button type="button" class="media-preview-expand" title="Open video" aria-label="Open video" onclick="openMessageMedia(${msg.id},'video')">⛶</button></div>`;
 else if(msg.media_kind==='audio')target.innerHTML=`<audio src="${url}" controls preload="metadata"></audio>${msg.transcript?`<div class="voice-transcript"><b>Voice transcript</b><br>${esc(msg.transcript)}</div>`:`<button class="secondary transcribe-button" onclick="transcribeVoice(${msg.id},this)">Transcribe voice</button>`}`;
 else target.innerHTML=`<a href="${url}" target="_blank" rel="noopener">Open attachment</a>`;
}
async function hydrateMessageMedia(ms){
 const mediaQueue=ms.filter(msg=>msg.media_available);let mediaCursor=0;
 for(const msg of mediaQueue){const cachedUrl=mediaPreviewCache.get(String(msg.id));if(cachedUrl)applyMediaPreview(msg,cachedUrl);}
 const pending=mediaQueue.filter(msg=>!mediaPreviewCache.has(String(msg.id))&&!mediaUnavailable.has(String(msg.id))&&!mediaHydrationInFlight.has(String(msg.id)));
 const mediaWorker=async()=>{while(mediaCursor<pending.length){const msg=pending[mediaCursor++],key=String(msg.id);mediaHydrationInFlight.add(key);try{
  let blob=await readPersistentMediaBlob(msg.id);
  if(!blob){
   await refreshSessionIfNeeded();
   const response=await fetch('/api/messages/'+msg.id+'/media',{headers:{Authorization:'Bearer '+token}});
   if(response.status===404){mediaUnavailable.add(key);applyMediaUnavailable(msg);continue;}
   if(response.status===401||response.status===403){const raw=await response.clone().text().catch(()=> '');if(/another device/i.test(raw))handleForcedLogout('other-device');else if(/account disabled/i.test(raw))handleForcedLogout('disabled');continue;}
   if(!response.ok)continue;
   blob=await response.blob();
   await writePersistentMediaBlob(msg.id,blob);
  }
  const url=URL.createObjectURL(blob);mediaObjectUrls.push(url);mediaPreviewCache.set(key,url);
  // Keep URLs for the full currently loaded conversation so older photo/video
  // messages remain openable while the user scrolls through chat history.
  applyMediaPreview(msg,url);
 }catch(e){console.warn('media preview failed',e)}finally{mediaHydrationInFlight.delete(key)}}};
 await Promise.all(Array.from({length:Math.min(2,pending.length)},()=>mediaWorker()));
}
window.addEventListener('pagehide',()=>{for(const url of mediaObjectUrls)URL.revokeObjectURL(url);mediaObjectUrls=[];mediaPreviewCache.clear();});
async function transcribeVoice(messageId,button){
 const old=button.textContent;button.disabled=true;button.textContent='Transcribing…';
 try{const result=await api('/messages/'+messageId+'/transcribe',{method:'POST'});const target=$('media-'+messageId);if(target){const panel=document.createElement('div');panel.className='voice-transcript';const title=document.createElement('b');title.textContent='Voice transcript';const body=document.createElement('div');body.textContent=result.transcript||'';panel.append(title,body);button.replaceWith(panel)}}
 catch(e){button.disabled=false;button.textContent=old;showModal('Voice transcription unavailable',e.message,true)}
}

let activeMessageLoad=0;

const customerMessageMemoryCache = new Map();
let customerMessageCacheDbPromise = null;
function customerMessageCacheKey(customerId){return String(me?.id||'guest')+':'+String(customerId)}
function customerMessageCacheDb(){
 if(!('indexedDB' in window))return Promise.resolve(null);
 if(customerMessageCacheDbPromise)return customerMessageCacheDbPromise;
 customerMessageCacheDbPromise=new Promise(resolve=>{
  const req=indexedDB.open('xwallet_customer_message_cache_v1',2);
  req.onupgradeneeded=()=>{const db=req.result;if(!db.objectStoreNames.contains('customers'))db.createObjectStore('customers',{keyPath:'key'});if(!db.objectStoreNames.contains('media'))db.createObjectStore('media',{keyPath:'key'});};
  req.onsuccess=()=>resolve(req.result);
  req.onerror=()=>resolve(null);
 });
 return customerMessageCacheDbPromise;
}
async function readPersistentMediaBlob(messageId){
 const db=await customerMessageCacheDb();if(!db)return null;
 return new Promise(resolve=>{
  try{const req=db.transaction('media','readonly').objectStore('media').get(String(messageId));req.onsuccess=()=>resolve(req.result?.blob instanceof Blob?req.result.blob:null);req.onerror=()=>resolve(null);}
  catch(_){resolve(null)}
 });
}
async function writePersistentMediaBlob(messageId,blob){
 const db=await customerMessageCacheDb();if(!db||!(blob instanceof Blob))return;
 try{await new Promise(resolve=>{const tx=db.transaction('media','readwrite');tx.objectStore('media').put({key:String(messageId),blob,saved_at:Date.now()});tx.oncomplete=tx.onerror=tx.onabort=()=>resolve();});}catch(_){}
}
async function readCustomerMessageCache(customerId){
 const key=customerMessageCacheKey(customerId);
 if(customerMessageMemoryCache.has(key))return customerMessageMemoryCache.get(key);
 const db=await customerMessageCacheDb();if(!db)return null;
 return new Promise(resolve=>{
  try{
   const req=db.transaction('customers','readonly').objectStore('customers').get(key);
   req.onsuccess=()=>{const messages=Array.isArray(req.result?.messages)?req.result.messages:null;if(messages)customerMessageMemoryCache.set(key,messages);resolve(messages);};
   req.onerror=()=>resolve(null);
  }catch(_){resolve(null)}
 });
}
async function writeCustomerMessageCache(customerId,messages){
 if(!Array.isArray(messages))return;
 const key=customerMessageCacheKey(customerId);
 // Keep the most recent 500 records in the browser cache. PostgreSQL remains
 // the authoritative permanent store and retains the complete conversation.
 const stable=messages.slice(-500);
 customerMessageMemoryCache.set(key,stable);
 const db=await customerMessageCacheDb();if(!db)return;
 try{
  await new Promise(resolve=>{
   const tx=db.transaction('customers','readwrite');
   tx.objectStore('customers').put({key,messages:stable,saved_at:Date.now()});
   tx.oncomplete=tx.onerror=tx.onabort=()=>resolve();
  });
 }catch(_){}
}
const customerHistoryMonitors = new Map();
function startCustomerHistoryMonitor(id, loadId, initialLastId=0){
 if(customerHistoryMonitors.has(id))return;
 let lastId=Number(initialLastId)||0;
 const task=(async()=>{
  for(let attempt=0;attempt<120;attempt++){
   await new Promise(resolve=>setTimeout(resolve,2000));
   let status;
   try{
    status=await api('/customers/'+id+'/messages/sync-status');
    const delta=await api('/customers/'+id+'/messages?after='+lastId+'&limit=500');
    if(Array.isArray(delta)&&delta.length){
     const key=customerMessageCacheKey(id);
     const existing=customerMessageMemoryCache.get(key)||[];
     const merged=[...existing,...delta];
     const unique=Array.from(new Map(merged.map(item=>[String(item.id),item])).values()).sort((a,b)=>Number(a.id)-Number(b.id)).slice(-500);
     lastId=unique.reduce((max,item)=>Math.max(max,Number(item.id)||0),lastId);
     writeCustomerMessageCache(id,unique).catch(()=>{});
     if(Number(activeCustomer)===Number(id)){
      renderMessageList(unique);
      activeLastMessageId=lastId;
     }
    }
    if(['error','offline'].includes(status.status)&&Number(activeCustomer)===Number(id)){
     const box=document.getElementById('history-sync-note');
     if(box)box.textContent='历史导入状态：'+(status.error||status.status);
    }
    if(['completed','error','offline','missing'].includes(status.status))break;
   }catch(e){console.warn('Customer history background refresh failed:',e.message);}
  }
 })().finally(()=>customerHistoryMonitors.delete(id));
 customerHistoryMonitors.set(id,task);
}
const customerGalleryObjectUrls=new Map();
let customerGalleryCustomerId=0,customerGalleryItems=[],customerGalleryFilter='all',customerGalleryOffset=0,customerGalleryHasMore=false,customerGalleryObserver=null,customerGalleryInFlight=new Set();
function closeCustomerMediaGallery(){const layer=document.getElementById('customer-media-gallery');if(layer)layer.classList.remove('visible');}
function ensureCustomerMediaGallery(){
 let layer=document.getElementById('customer-media-gallery');if(layer)return layer;
 layer=document.createElement('div');layer.id='customer-media-gallery';
 layer.innerHTML=`<div class="media-gallery-panel"><div class="media-gallery-head"><div><b style="font-size:17px">Photos & Videos</b><div id="media-gallery-count" class="muted">Loading history…</div></div><button class="secondary" onclick="closeCustomerMediaGallery()">✕ Close</button></div><div class="media-gallery-tabs"><button id="media-gallery-all" class="active" onclick="filterCustomerMediaGallery('all')">All</button><button id="media-gallery-photos" onclick="filterCustomerMediaGallery('image')">Photos</button><button id="media-gallery-videos" onclick="filterCustomerMediaGallery('video')">Videos</button></div><div id="media-gallery-grid" class="media-gallery-grid"><div class="muted">Loading historical media…</div></div><div style="padding:10px 16px;border-top:1px solid #34445d;display:flex;justify-content:center"><button id="media-gallery-more" class="secondary" onclick="loadMoreCustomerMediaGallery()" style="display:none">Load more history</button></div></div>`;
 layer.addEventListener('click',e=>{if(e.target===layer)closeCustomerMediaGallery()});document.body.appendChild(layer);return layer;
}
async function openCustomerMediaGallery(customerId){
 customerGalleryCustomerId=Number(customerId);customerGalleryFilter='all';customerGalleryOffset=0;customerGalleryItems=[];customerGalleryHasMore=false;
 const layer=ensureCustomerMediaGallery();layer.classList.add('visible');
 $('media-gallery-grid').innerHTML='<div class="muted">正在读取该客户历史照片和视频…</div>';$('media-gallery-count').textContent='Loading history…';
 ['all','photos','videos'].forEach((key)=>$('media-gallery-'+key)?.classList.toggle('active',key==='all'));
 try{
  const result=await api('/customers/'+customerGalleryCustomerId+'/media?limit=2000&offset=0');
  if(customerGalleryCustomerId!==Number(customerId))return;
  customerGalleryItems=result.items||[];customerGalleryOffset=Number(result.next_offset)||customerGalleryItems.length;customerGalleryHasMore=!!result.has_more;
  $('media-gallery-count').textContent=customerGalleryItems.length+' historical photos/videos';$('media-gallery-more').style.display=customerGalleryHasMore?'inline-block':'none';
  renderCustomerMediaGallery();
 }catch(e){$('media-gallery-grid').innerHTML='<div class="muted">历史媒体加载失败：'+esc(e.message)+'</div>';$('media-gallery-count').textContent='Unable to load';}
}
function filterCustomerMediaGallery(kind){customerGalleryFilter=kind;['all','photos','videos'].forEach(key=>$('media-gallery-'+key)?.classList.toggle('active',key===(kind==='image'?'photos':kind==='video'?'videos':'all')));renderCustomerMediaGallery();}
function renderCustomerMediaGallery(){
 const list=customerGalleryItems.filter(item=>customerGalleryFilter==='all'||item.kind===customerGalleryFilter);
 $('media-gallery-grid').innerHTML=list.length?list.map(item=>{const url=customerGalleryObjectUrls.get(String(item.id));return `<div class="media-gallery-item" data-media-id="${item.id}" id="gallery-media-${item.id}" onclick="openGalleryMedia(${item.id})">${url?(item.kind==='image'?`<img src="${url}" alt="Telegram photo" loading="lazy">`:`<video src="${url}" muted playsinline preload="metadata"></video><span style="position:absolute;font-size:28px;text-shadow:0 2px 8px #000">▶</span>`):`<div class="media-gallery-placeholder">${item.kind==='video'?'▶ Video':'▧ Photo'}<br>Loading…</div>`}<div class="media-gallery-date">${esc(formatMyanmar(item.sent_at))} · ${esc(item.sender||'')}</div></div>`}).join(''):'<div class="muted" style="padding:18px">该客户目前没有已同步的历史照片或视频。</div>';
 observeCustomerGalleryCards();
}
function observeCustomerGalleryCards(){
 const grid=$('media-gallery-grid');if(!grid)return;
 if(customerGalleryObserver)customerGalleryObserver.disconnect();
 const cards=Array.from(grid.querySelectorAll('[data-media-id]')).filter(card=>!customerGalleryObjectUrls.has(String(card.dataset.mediaId)));
 if(!cards.length)return;
 if(typeof IntersectionObserver==='undefined'){hydrateCustomerMediaGallery(cards.slice(0,24).map(card=>customerGalleryItems.find(item=>String(item.id)===card.dataset.mediaId)).filter(Boolean));return;}
 customerGalleryObserver=new IntersectionObserver(entries=>{for(const entry of entries){if(!entry.isIntersecting)continue;const card=entry.target,id=String(card.dataset.mediaId);customerGalleryObserver.unobserve(card);const item=customerGalleryItems.find(row=>String(row.id)===id);if(item&&!customerGalleryInFlight.has(id)){customerGalleryInFlight.add(id);hydrateCustomerMediaGallery([item]).finally(()=>customerGalleryInFlight.delete(id));}}},{root:grid,rootMargin:'280px'});
 cards.forEach(card=>customerGalleryObserver.observe(card));
}
let customerGalleryActiveDownloads=0;
const customerGalleryDownloadQueue=[];
const customerGalleryQueuedIds=new Set();
const CUSTOMER_GALLERY_MAX_DOWNLOADS=3;
function setCustomerGalleryCardMedia(item,url){
 const key=String(item.id),card=document.getElementById('gallery-media-'+item.id);
 customerGalleryObjectUrls.set(key,url);
 if(!card)return;
 const date=card.querySelector('.media-gallery-date')?.outerHTML||'';
 card.innerHTML=(item.kind==='image'?`<img src="${url}" alt="Telegram photo" loading="lazy">`:`<video src="${url}" muted playsinline preload="metadata"></video><span style="position:absolute;font-size:28px;text-shadow:0 2px 8px #000">▶</span>`)+date;
}
function setCustomerGalleryCardError(item){
 const card=document.getElementById('gallery-media-'+item.id);if(!card)return;
 const date=card.querySelector('.media-gallery-date')?.outerHTML||'';
 card.innerHTML=`<div class="media-gallery-placeholder">${item.kind==='video'?'▶ Video':'▧ Photo'}<br>Could not load<br><button type="button" class="secondary" style="margin-top:7px;padding:5px 10px" onclick="event.stopPropagation();retryCustomerGalleryMedia(${Number(item.id)})">Retry</button></div>`+date;
}
async function loadOneCustomerGalleryMedia(item){
 const key=String(item.id);
 try{
  // Reuse the same persistent IndexedDB media cache used by chat previews.
  let blob=await readPersistentMediaBlob(item.id);
  if(!blob){
   await refreshSessionIfNeeded();
   const response=await fetch(item.media_url,{headers:{Authorization:'Bearer '+token}});
   if(response.status===401||response.status===403){
    const raw=await response.clone().text().catch(()=> '');
    if(/another device/i.test(raw))handleForcedLogout('other-device');
    else if(/account disabled/i.test(raw))handleForcedLogout('disabled');
    throw new Error('Session expired or access denied');
   }
   if(!response.ok)throw new Error('Media request returned HTTP '+response.status);
   blob=await response.blob();
   if(!blob||!blob.size)throw new Error('Empty media response');
   await writePersistentMediaBlob(item.id,blob);
  }
  const url=URL.createObjectURL(blob);
  setCustomerGalleryCardMedia(item,url);
 }catch(e){
  console.warn('Historical media unavailable',item.id,e.message);
  setCustomerGalleryCardError(item);
 }finally{
  customerGalleryQueuedIds.delete(key);
 }
}
function drainCustomerGalleryDownloadQueue(){
 while(customerGalleryActiveDownloads<CUSTOMER_GALLERY_MAX_DOWNLOADS&&customerGalleryDownloadQueue.length){
  const job=customerGalleryDownloadQueue.shift();
  customerGalleryActiveDownloads++;
  loadOneCustomerGalleryMedia(job.item).then(job.resolve).finally(()=>{
   customerGalleryActiveDownloads--;
   drainCustomerGalleryDownloadQueue();
  });
 }
}
async function hydrateCustomerMediaGallery(items){
 const jobs=[];
 for(const item of (items||[])){
  const key=String(item.id);
  if(customerGalleryObjectUrls.has(key)||customerGalleryQueuedIds.has(key))continue;
  customerGalleryQueuedIds.add(key);
  jobs.push(new Promise(resolve=>{
   customerGalleryDownloadQueue.push({item,resolve});
  }));
 }
 drainCustomerGalleryDownloadQueue();
 await Promise.all(jobs);
}
function retryCustomerGalleryMedia(messageId){
 const item=customerGalleryItems.find(row=>Number(row.id)===Number(messageId));
 if(!item||customerGalleryQueuedIds.has(String(messageId)))return;
 const card=document.getElementById('gallery-media-'+messageId);
 if(card)card.innerHTML=`<div class="media-gallery-placeholder">${item.kind==='video'?'▶ Video':'▧ Photo'}<br>Retrying…</div>`+(card.querySelector('.media-gallery-date')?.outerHTML||'');
 hydrateCustomerMediaGallery([item]);
}
async function loadMoreCustomerMediaGallery(){
 const button=$('media-gallery-more');if(!button||!customerGalleryHasMore)return;button.disabled=true;button.textContent='Loading…';
 try{const result=await api('/customers/'+customerGalleryCustomerId+'/media?limit=2000&offset='+customerGalleryOffset);const added=result.items||[];customerGalleryItems.push(...added);customerGalleryOffset=Number(result.next_offset)||customerGalleryOffset+added.length;customerGalleryHasMore=!!result.has_more;$('media-gallery-count').textContent=customerGalleryItems.length+' historical photos/videos';renderCustomerMediaGallery();}
 catch(e){showModal('历史媒体加载失败',e.message,true)}finally{button.disabled=false;button.textContent='Load more history';button.style.display=customerGalleryHasMore?'inline-block':'none';}
}
function openGalleryMedia(messageId){
 const item=customerGalleryItems.find(row=>Number(row.id)===Number(messageId));const url=customerGalleryObjectUrls.get(String(messageId));if(!item||!url)return;
 let layer=document.getElementById('customer-media-lightbox');if(!layer){layer=document.createElement('div');layer.id='customer-media-lightbox';layer.style.cssText='position:fixed;inset:0;z-index:100600;background:rgba(0,0,0,.94);display:flex;align-items:center;justify-content:center;padding:28px';layer.innerHTML='<button style="position:absolute;right:24px;top:18px;font-size:28px;background:transparent" onclick="document.getElementById(\'customer-media-lightbox\').remove()">×</button><div id="customer-media-lightbox-content" style="max-width:94vw;max-height:88vh"></div>';layer.addEventListener('click',e=>{if(e.target===layer)layer.remove()});document.body.appendChild(layer);}
 const content=layer.querySelector('#customer-media-lightbox-content');content.innerHTML='';
 if(item.kind==='image'){const img=document.createElement('img');img.src=url;img.alt='Telegram photo';img.style.cssText='max-width:94vw;max-height:88vh;object-fit:contain';content.appendChild(img);}else{const video=document.createElement('video');video.src=url;video.controls=true;video.autoplay=true;video.playsInline=true;video.style.cssText='max-width:94vw;max-height:88vh';content.appendChild(video);}
}
let contextCustomerId=null;
function selectedWorkspaceEmployeeId(){
 const selected=$('inbox-employee-filter')?.value||'';
 return me&&['superadmin','admin'].includes(me.role)&&selected?Number(selected):null;
}
function openCustomerContextMenu(event, customerId){
 event.preventDefault();event.stopPropagation();contextCustomerId=Number(customerId);
 const menu=$('customer-context-menu');const c=customers.find(x=>Number(x.id)===contextCustomerId);
 if(!menu||!c)return;
 const buttons=menu.querySelectorAll('button');
 buttons[0].textContent=c.is_archived?'↩ Unarchive':'▣ Archive';
 buttons[1].textContent=c.is_pinned?'📌 Unpin':'📌 Pin';
 menu.style.left=Math.max(8,Math.min(event.clientX,window.innerWidth-230))+'px';
 menu.style.top=Math.max(8,Math.min(event.clientY,window.innerHeight-150))+'px';
 menu.classList.add('visible');
}
// Capture the context-menu event centrally so employee rows receive the same
// CRM menu and the browser's native right-click menu is always suppressed.
document.addEventListener('contextmenu',event=>{
 const row=event.target.closest?.('.inbox-customer-item[data-customer-id]');
 if(!row)return;
 event.preventDefault();
 openCustomerContextMenu(event,Number(row.dataset.customerId));
},true);
async function customerMenuAction(action){
 const id=contextCustomerId;const menu=$('customer-context-menu');menu?.classList.remove('visible');if(!id)return;
 const c=customers.find(x=>Number(x.id)===id);
 try{
  const targetUserId=selectedWorkspaceEmployeeId();
  const targetField=targetUserId?{target_user_id:targetUserId}:{};
  if(action==='archive')await api('/customers/'+id+'/workspace-state',{method:'POST',body:JSON.stringify({...targetField,archived:!c?.is_archived})});
  else if(action==='pin')await api('/customers/'+id+'/workspace-state',{method:'POST',body:JSON.stringify({...targetField,pinned:!c?.is_pinned})});
  else if(action==='unread'){
   await api('/customers/'+id+'/workspace-state',{method:'POST',body:JSON.stringify({...targetField,manual_unread:true})});
   // A locally cached read cursor must not override an explicit manual-unread action.
   readCursorByCustomer.delete(Number(id));
   if(c){c.manual_unread=true;c.unread=Math.max(1,Number(c.unread)||0);}
  }
  await renderInbox();
 }catch(e){showModal('Customer action failed',e.message,true);}
}
document.addEventListener('click',e=>{const menu=$('customer-context-menu');if(menu&&!menu.contains(e.target))menu.classList.remove('visible')});
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('customer-context-menu')?.classList.remove('visible')});

async function openCustomer(id){
 savedMessagesGroupMode=false;
 const loadId=++activeMessageLoad;activeCustomer=id;activeLastMessageId=0;
 const c=customers.find(x=>Number(x.id)===Number(id));
 const openedMessageCursor=Number(c?.last_message_id||0);
 readCursorByCustomer.set(Number(id),openedMessageCursor);
 if(c){c.unread=0;c.manual_unread=false;}
 // Move the blue selection to the row that was actually clicked and remove its
 // red unread counter immediately, without waiting for message history/network.
 document.querySelectorAll('.inbox-customer-item.is-selected').forEach(row=>row.classList.remove('is-selected'));
 const selectedRow=document.querySelector('.inbox-customer-item[data-customer-id="'+Number(id)+'"]');
 if(selectedRow){
  selectedRow.classList.add('is-selected');
  selectedRow.classList.remove('is-manual-unread');
  selectedRow.querySelector('.inbox-unread-badge')?.remove();
 }
 // Persist the read cursor immediately. Once saved, refresh the server-backed
 // inbox so the red count stays cleared after the next poll or page refresh.
 const markReadImmediately=api('/customers/'+id+'/read'+(selectedWorkspaceEmployeeId()?'?target_user_id='+selectedWorkspaceEmployeeId():''),{method:'POST'}).then(result=>{
  readCursorByCustomer.set(Number(id),Number(result?.last_read_message_id||openedMessageCursor));
  if(loadId===activeMessageLoad&&Number(activeCustomer)===Number(id)){
   if(c){c.unread=0;c.manual_unread=false;}
   renderInbox().catch(e=>console.warn('Inbox read-state refresh failed:',e.message));
  }
 }).catch(e=>console.warn('Could not mark opened customer as read:',e.message));
 $('chathead').innerHTML=`<div style="display:flex;align-items:center;justify-content:space-between;gap:12px"><div style="display:flex;align-items:center;gap:10px;min-width:0"><img id="chat-header-avatar-${id}" class="customer-avatar" src="/static/logos/telegram.svg" alt="Customer avatar" style="width:36px;height:36px;min-width:36px;border-radius:50%;object-fit:cover;cursor:zoom-in" onclick="openCustomerAvatar(event,${id})"><b>${esc(c?.alias||('Customer '+id))}${c?.profile_marked?' ✓':''}</b></div>${c?.business_label?`<span class="business-label-badge">${esc(c.business_label)}</span>`:''}<button type="button" class="secondary" style="flex:0 0 auto;padding:7px 10px" onclick="openCustomerMediaGallery(${id})">▦ Photos & Videos</button></div>`;
 (async()=>{try{let url=inboxAvatarUrls.get(String(id));if(!url){const r=await fetch('/api/customers/'+id+'/avatar',{headers:{Authorization:'Bearer '+token},cache:'no-store'});if(!r.ok)return;url=URL.createObjectURL(await r.blob());inboxAvatarUrls.set(String(id),url);}const img=$('chat-header-avatar-'+id);if(img)img.src=url;}catch(e){}})();
 $('messages').innerHTML='';
 const key=customerMessageCacheKey(id);
 let cached=customerMessageMemoryCache.get(key);
 if(!Array.isArray(cached)){
  // Bound IndexedDB startup delay. The database/API fallback continues in the background.
  cached=await Promise.race([readCustomerMessageCache(id),new Promise(resolve=>setTimeout(()=>resolve(null),350))]);
 }
 if(loadId!==activeMessageLoad||Number(activeCustomer)!==Number(id))return;
 const hasCache=Array.isArray(cached)&&cached.length>0;
 if(hasCache){
  renderMessageList(cached);
  activeLastMessageId=cached.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
 }else{
  $('messages').innerHTML='<div class="muted" style="padding:12px">正在加载已保存的聊天记录…</div>';
 }
 const cachedLastId=activeLastMessageId;
 // Do not await the network refresh: cached messages stay visible and clickable.
 (async()=>{
  try{
   const path=hasCache
    ? '/customers/'+id+'/messages?after='+cachedLastId+'&limit=200'
    : '/customers/'+id+'/messages?limit=500';
   const ms=await api(path);
   if(loadId!==activeMessageLoad||Number(activeCustomer)!==Number(id))return;
   let display=ms;
   if(hasCache){
    if(ms.length){
     const merged=[...cached,...ms];
     display=Array.from(new Map(merged.map(item=>[String(item.id),item])).values()).sort((a,b)=>Number(a.id)-Number(b.id)).slice(-500);
     renderMessageList(display);
     activeLastMessageId=display.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
     writeCustomerMessageCache(id,display).catch(()=>{});
    }
   }else{
    if(ms.length)renderMessageList(ms);
    else $('messages').innerHTML='<div class="muted" style="padding:12px"><span id="history-sync-note">首次历史记录正在后台导入；聊天窗口无需等待，消息到达数据库后会自动显示。</span></div>';
    activeLastMessageId=ms.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
    writeCustomerMessageCache(id,ms).catch(()=>{});
   }
   loadTags().catch(e=>console.warn('Customer tags load failed:',e.message));
   const status=await api('/customers/'+id+'/messages/sync-status');
   if(['pending','queued','running'].includes(status.status))startCustomerHistoryMonitor(id,loadId,activeLastMessageId);
   else if(status.status==='completed'&&!hasCache){
    const delta=await api('/customers/'+id+'/messages?after='+activeLastMessageId+'&limit=500');
    if(delta.length&&loadId===activeMessageLoad&&Number(activeCustomer)===Number(id)){
     const merged=[...ms,...delta].sort((a,b)=>Number(a.id)-Number(b.id)).slice(-500);
     renderMessageList(merged);activeLastMessageId=merged.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);
     writeCustomerMessageCache(id,merged).catch(()=>{});
    }
   }
  }catch(e){
   if(loadId===activeMessageLoad&&!hasCache)$('messages').innerHTML='<div class="muted" style="padding:12px">聊天记录加载失败：'+esc(e.message)+'</div>';
   console.warn('Customer messages background refresh failed:',e.message);
  }
 })();
}

async function refreshActiveConversation(expectedLastId){
 if(!activeCustomer||activeRefreshInFlight||Number(expectedLastId||0)<=activeLastMessageId)return;
 const customerId=activeCustomer;
 activeRefreshInFlight=(async()=>{
  try{
   const cursor=activeLastMessageId;
   const delta=await api('/customers/'+customerId+'/messages?after='+cursor+'&limit=100');
   if(Number(activeCustomer)!==Number(customerId))return;
   if(delta.length){
    const key=customerMessageCacheKey(customerId);
    const existing=customerMessageMemoryCache.get(key)||[];
    const merged=Array.from(new Map([...existing,...delta].map(item=>[String(item.id),item])).values()).sort((a,b)=>Number(a.id)-Number(b.id)).slice(-500);
    renderMessageList(merged);
    activeLastMessageId=merged.reduce((max,item)=>Math.max(max,Number(item.id)||0),cursor);
    writeCustomerMessageCache(customerId,merged).catch(()=>{});
    api('/customers/'+customerId+'/read'+(selectedWorkspaceEmployeeId()?'?target_user_id='+selectedWorkspaceEmployeeId():''),{method:'POST'}).catch(()=>{});
   }
  }catch(e){console.warn('Live conversation refresh failed:',e.message)}
 })().finally(()=>{activeRefreshInFlight=null});
 return activeRefreshInFlight;
}
async function send(){if(!activeCustomer)return;let text=$('compose').value.trim();if(!text)return;try{const customerId=activeCustomer;await api('/customers/'+customerId+'/send',{method:'POST',body:JSON.stringify({text})});$('compose').value='';if(savedMessagesGroupMode){savedMessagesGroupCache=null;await renderInbox();await openSavedMessagesGroup();return;}const ms=await api('/customers/'+customerId+'/messages');await writeCustomerMessageCache(customerId,ms);if(Number(activeCustomer)===Number(customerId)){await renderMessageList(ms);activeLastMessageId=ms.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);}await renderInbox()}catch(e){showModal('Send failed',e.message,true)}}
async function sendAttachment(){
 if(!activeCustomer)return showModal('请选择客户','请先从左侧选择一个客户。',true);
 const input=$('attach-file'),file=input.files[0];if(!file)return;
 const caption=$('compose').value.trim();const form=new FormData();form.append('file',file);form.append('caption',caption);
 try{
  const response=await fetch('/api/customers/'+activeCustomer+'/upload',{method:'POST',headers:{Authorization:'Bearer '+token},body:form});
  const raw=await response.text();let data={};try{data=raw?JSON.parse(raw):{}}catch{}
  if(!response.ok)throw Error(data.detail||'Upload failed');
  clearAttachmentPreview();$('compose').value='';const customerId=activeCustomer;const ms=await api('/customers/'+customerId+'/messages');await writeCustomerMessageCache(customerId,ms);if(Number(activeCustomer)===Number(customerId)){await renderMessageList(ms);activeLastMessageId=ms.reduce((max,item)=>Math.max(max,Number(item.id)||0),0);}await renderInbox();
 }catch(e){showModal('媒体发送失败',e.message,true);input.value=''}
}
// Clipboard images are staged for review; nothing is sent until Sent is pressed.
function previewAttachment(){
 const input=$('attach-file'),file=input&&input.files&&input.files[0];if(!file)return;
 const box=$('clipboard-preview');if(!box)return;
 box.innerHTML='';
 if(file.type.startsWith('image/')){
  const img=document.createElement('img');img.src=URL.createObjectURL(file);img.alt='Image preview';box.appendChild(img);
 }
 const meta=document.createElement('div');meta.className='preview-meta';meta.textContent=file.name+' · '+Math.ceil(file.size/1024)+' KB';box.appendChild(meta);
 const remove=document.createElement('button');remove.type='button';remove.className='secondary';remove.textContent='取消';remove.onclick=clearAttachmentPreview;box.appendChild(remove);
 box.classList.add('visible');
}
function clearAttachmentPreview(){
 const input=$('attach-file');if(input)input.value='';
 const box=$('clipboard-preview');if(box){box.classList.remove('visible');box.innerHTML='';}
}
async function sendCurrentMessage(){
 const input=$('attach-file');
 if(input&&input.files&&input.files.length){await sendAttachment();return;}
 await send();
}
$('compose').addEventListener('paste',event=>{
 const items=Array.from(event.clipboardData&&event.clipboardData.items||[]);
 const imageItem=items.find(item=>item.kind==='file'&&item.type.startsWith('image/'));
 if(!imageItem)return;
 const file=imageItem.getAsFile();if(!file)return;
 event.preventDefault();
 const ext=(file.type.split('/')[1]||'png').replace('jpeg','jpg');
 const namedFile=new File([file],'clipboard-image-'+Date.now()+'.'+ext,{type:file.type});
 const transfer=new DataTransfer();transfer.items.add(namedFile);
 $('attach-file').files=transfer.files;
 previewAttachment();
});

let centerNoticeCustomerId=null;
function showCenterNotice(n){
 if(!n)return;centerNoticeCustomerId=n.customer_id||null;
 $('center-notice-title').textContent=n.title||'New notification';
 $('center-notice-body').textContent=n.body||n.title||'';
 $('center-notice-layer').classList.add('visible');
}
function dismissCenterNotice(){$('center-notice-layer').classList.remove('visible');}
async function openCenterNoticeCustomer(){
 const id=centerNoticeCustomerId;dismissCenterNotice();
 if(id){try{await openCustomer(id)}catch(e){showModal('无法打开客户',e.message,true)}}
}
async function forwardMessage(messageId){
 const source=customers.find(c=>c.id===activeCustomer);
 const targets=customers.filter(c=>c.id!==activeCustomer && source && c.account_id===source.account_id);
 if(!targets.length)return showModal('没有可转发的客户','当前 Telegram 账号下没有其他可访问的客户。',true);
 showModal('Forward message','选择同一个 Telegram 账号下的目标客户。',false,
  '<label>转发到</label><select id="forward-target">'+targets.map(c=>`<option value="${c.id}">${esc(c.alias)}</option>`).join('')+'</select>');
 $('modal-confirm').textContent='转发';
 $('modal-confirm').onclick=async()=>{try{await api('/messages/'+messageId+'/forward',{method:'POST',body:JSON.stringify({target_customer_id:Number($('forward-target').value)})});showModal('转发成功','消息已转发到所选 Telegram 客户。');}catch(e){showModal('转发失败',e.message,true)}};
}
function toggleEmoji(){$('emoji-panel').classList.toggle('hidden')}
function insertEmoji(emoji){const box=$('compose');box.value+=emoji;box.focus()}

const profileFields={'Nickname':'profile-nickname','Business Label':'profile-business-label','Age':'profile-age','Retired':'profile-retired','Currently Working':'profile-working','Current Job Title / Occupation':'profile-job','Marital Status':'profile-single','Living Alone':'profile-alone','Location':'profile-location'};
async function loadTags(){let tags=await api('/customers/'+activeCustomer+'/tags');const byKey={};tags.forEach(t=>byKey[t.key]=t);Object.entries(profileFields).forEach(([key,id])=>{const el=$(id);if(el)el.value=byKey[key]?.value||'';});$('tags').innerHTML=tags.filter(t=>!profileFields[t.key]).map(t=>`<div class="card"><b>${esc(t.key)}</b>: ${esc(t.value)}</div>`).join('')}
async function saveCustomerProfile(){if(!activeCustomer)return showModal('Select a customer','Choose a customer from the chat list first.',true);try{for(const [key,id] of Object.entries(profileFields)){if(key==='Business Label'&&!['superadmin','admin'].includes(me?.role))continue;const value=$(id).value.trim();await api('/customers/'+activeCustomer+'/tags',{method:'POST',body:JSON.stringify({key,value,scope:'shared'})});}await loadTags();await renderInbox();showModal('Customer profile saved','The profile is saved as shared customer information and will be visible to authorized employees assigned to this customer.')}catch(e){showModal('Save failed',e.message,true)}}
async function deleteTag(id){try{await api('/tags/'+id,{method:'DELETE'});await loadTags()}catch(e){showModal('Delete failed',e.message,true)}}
function hasPermission(permission){return !!me&&(me.role==='superadmin'||(me.role==='admin'&&(permission==='stats.view'||(me.permissions||[]).includes(permission))));}
function updateAdminExpiryPreview(){
 const preview=$('new-admin-expiry-preview');if(!preview)return;
 const exact=$('new-admin-expires-at')?.value;
 let end=null;
 if(exact){const d=new Date(exact);if(!Number.isNaN(d.getTime()))end=d;}
 else{const now=new Date(),v=$('new-admin-validity')?.value||'1m';end=new Date(now);if(v==='10s')end=new Date(now.getTime()+10000);else if(v==='1d')end=new Date(now.getTime()+86400000);else if(v==='7d')end=new Date(now.getTime()+7*86400000);else{const months={'1m':1,'3m':3,'6m':6,'1y':12}[v]||1;const day=end.getDate();end.setDate(1);end.setMonth(end.getMonth()+months);const last=new Date(end.getFullYear(),end.getMonth()+1,0).getDate();end.setDate(Math.min(day,last));}}
 preview.textContent=end?'预计到期时间：'+end.toLocaleString()+(exact?'（指定时间）':'（按所选期限计算）'):'请选择有效的到期时间。';
}
function formatAdminExpiry(value){if(!value)return '未设置';const d=new Date(value);return Number.isNaN(d.getTime())?value:d.toLocaleString();}
function updateNewRolePermissions(){
 const box=$('new-admin-permissions');if(!box)return;
 const role=$('newrole').value;
 const show=!!me&&role==='admin'&&(me.role==='superadmin'||hasPermission('users.create_admin'));
 box.classList.toggle('hidden',!show);const quotaBox=$('new-admin-quotas');if(quotaBox)quotaBox.classList.toggle('hidden',!(show&&me?.role==='superadmin'));
 box.querySelectorAll('input').forEach(x=>{
  const allowed=me?.role==='superadmin'||hasPermission(x.value);
  x.closest('label').classList.toggle('hidden',!allowed);
  if(!show||!allowed)x.checked=false;
 });
 // Match the selected role to the team with the same name by default.
 const teamSelect=$('newteam');
 if(teamSelect){const expected={chatting:'chatting',finding:'finding',online_service:'online service',admin:'admin'}[role];const match=[...teamSelect.options].find(o=>o.value&&o.value!=='auto'&&o.value!=='none'&&o.textContent.trim().toLowerCase()===expected);teamSelect.value=match?match.value:'auto';}
 updateAdminExpiryPreview();
}
async function editAdminPermissions(id,username,current){
 if(!me||me.role!=='superadmin')return;
 const row=(window.xwalletAdminUsers||[]).find(u=>Number(u.id)===Number(id))||{};
 const keys=['users.create_employee','users.create_admin','teams.manage','telegram.connect','telegram.sync','customers.assign','users.manage_status','users.delete','users.reset_password','users.manage_team','users.manage_2fa','stats.view'];
 const labels=['创建员工','创建管理员','创建团队 / 团队管理','连接 Telegram 个人账号','同步 Telegram 客户','分配 / 取消分配客户','禁用 / 恢复员工账号','删除员工账号','重置员工密码','修改员工团队','管理员工 2FA','查看员工统计'];
 const tier=row.plan_tier||'PROFESSIONAL';
 const dateValue=row.expires_at?(()=>{const d=new Date(row.expires_at);return Number.isNaN(d.getTime())?'':new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16)})():'';
 const html=`<div class="permission-box">${keys.map((k,i)=>`<label><input type="checkbox" class="edit-permission" value="${k}" ${current.includes(k)?'checked':''}>${labels[i]}</label>`).join('')}</div>
 <div class="admin-expiry-box"><b>管理员套餐等级</b><label>套餐等级<select id="edit-admin-tier"><option value="STARTER" ${tier==='STARTER'?'selected':''}>基础版 · STARTER</option><option value="PROFESSIONAL" ${tier==='PROFESSIONAL'?'selected':''}>专业版 · PROFESSIONAL</option><option value="ENTERPRISE" ${tier==='ENTERPRISE'?'selected':''}>企业版 · ENTERPRISE</option></select></label>
 <b>更新登录有效日期</b><label>有效期限<select id="edit-admin-validity"><option value="10s">10 秒（测试）</option><option value="1d">1 天</option><option value="7d">7 天</option><option value="1m" selected>1 个月</option><option value="3m">3 个月</option><option value="6m">6 个月</option><option value="1y">1 年</option></select></label>
 <label>指定到期日期和时间（填写后优先）<input id="edit-admin-expires-at" type="datetime-local" value="${dateValue}"></label>
 <div class="expiry-preview">保存后立即更新套餐权限及登录有效期。到期后管理员会被强制退出；恢复账号需由超级管理员操作。</div></div>`;
 showModal('设置管理员权限',`为 ${username} 更新功能权限、套餐等级和登录有效日期。`,false,html);
 $('modal-confirm').textContent='保存权限';
 $('modal-confirm').onclick=async()=>{
  const permissions=Array.from(document.querySelectorAll('.edit-permission:checked')).map(x=>x.value);
  const admin_expires_at=$('edit-admin-expires-at')?.value?new Date($('edit-admin-expires-at').value).toISOString():null;
  try{
   await api('/admin/users/'+id+'/permissions',{method:'PUT',body:JSON.stringify({permissions,admin_plan_tier:$('edit-admin-tier').value,admin_validity:$('edit-admin-validity').value,admin_expires_at})});
   showModal('权限已更新',username+' 的功能权限、套餐等级和登录有效日期已保存。');
   loadAdmin().catch(err=>console.warn('Admin panel refresh failed:',err));
  }catch(e){showModal('保存权限失败',e.message,true)}
 };
}
async function deleteUserAccount(id,username){showModal('确认删除员工账号',`确定删除 ${username} 吗？该操作会立即禁用账号并保留历史聊天、分配及审计记录。`,true);$('modal-confirm').textContent='确认删除';$('modal-confirm').onclick=async()=>{try{await api('/admin/users/'+id,{method:'DELETE'});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('账号已删除',username+' 已被停用，历史记录保留。')}catch(e){showModal('删除失败',e.message,true)}};}
let upgradeContactUrl='';
async function loadUpgradeContact(){
 if(!['superadmin','admin'].includes(me?.role))return;
 const cfg=await api('/admin/upgrade-contact');
 upgradeContactUrl=cfg.telegram_url||'';
 if(me?.role==='superadmin'){
  $('upgrade-contact-username').value=cfg.telegram_username||'';
  $('upgrade-contact-status').textContent=cfg.telegram_username?'当前联系账号：@'+cfg.telegram_username:'尚未设置升级联系账号';
 }
}
async function saveUpgradeContact(button){
 const old=button?.textContent;if(button){button.disabled=true;button.textContent='保存中…'}
 try{
  const cfg=await api('/admin/upgrade-contact',{method:'PUT',body:JSON.stringify({telegram_username:$('upgrade-contact-username').value.trim()})});
  upgradeContactUrl=cfg.telegram_url||'';
  $('upgrade-contact-status').textContent=cfg.telegram_username?'已保存：@'+cfg.telegram_username:'已清空升级联系账号';
  showModal('升级联系账号已保存',cfg.telegram_username?'额度达到上限时，管理员可通过此 Telegram 联系账号申请升级。':'升级联系账号已清空。');
 }catch(e){showModal('保存失败',e.message,true)}
 finally{if(button){button.disabled=false;button.textContent=old||'保存联系账号'}}
}
function openUpgradeContact(termLabel,planLabel){
 if(!upgradeContactUrl){showModal('暂未配置升级联系账号','请联系超级管理员设置套餐升级 Telegram 联系账号。',true);return;}
 const message=`您好，我想咨询 X-WALLET 套餐升级。套餐类型：${termLabel||'套餐升级'}；方案：${planLabel||selectedUpgradeTier}。请提供价格、付款方式及开通流程。`;
 const url=upgradeContactUrl+(upgradeContactUrl.includes('?')?'&':'?')+'text='+encodeURIComponent(message);
 window.open(url,'_blank','noopener,noreferrer');
}
const quotaPlanCatalog={
 STARTER:{telegram:5,employees:5,admins:1,monthly:100,annual:1000,annualOriginal:1200,tagline:'适合小型团队 · 基础管理权限'},
 PROFESSIONAL:{telegram:20,employees:20,admins:5,monthly:200,annual:2000,annualOriginal:2400,tagline:'适合成长团队 · 扩展管理权限'},
 ENTERPRISE:{telegram:50,employees:50,admins:'无限制',monthly:500,annual:5000,annualOriginal:6000,tagline:'适合大型团队 · 完整扩展额度'}
};
let selectedUpgradeTerm='monthly';
let selectedUpgradeTier='STARTER';
function quotaPlanMarkup(kind,count,limit){
 const usageLabel=kind==='employee'?'员工账号':(kind==='admin'?'管理员账号':(kind==='feature'?'套餐功能':'Telegram 个人账号'));
 return `<div class="plan-upgrade-shell">
  <div class="plan-upgrade-brand"><span class="plan-brand-mark">X</span><div><b>X-WALLET</b><small>SUBSCRIPTION & ACCESS CENTER</small></div><span class="plan-secure">SECURE PLAN PORTAL</span></div>
  <div class="plan-upgrade-head"><span class="plan-kicker">PLAN LIMIT NOTIFICATION</span><h2>套餐额度已达到上限</h2><p>${kind==='feature'?'当前账号套餐不包含此项管理权限。请选择适合团队规模的套餐，升级后即可启用对应功能。':`当前${usageLabel}额度已使用完毕（${count}/${limit}）。选择适合团队规模的套餐，升级后获得对应账号与管理权限。`}</p></div>
  <div class="plan-term-tabs" role="tablist">
   <button type="button" class="plan-term active" data-term="monthly" onclick="selectUpgradeTerm('monthly')"><b>月租套餐</b><small>按月订阅</small></button>
   <button type="button" class="plan-term" data-term="annual" onclick="selectUpgradeTerm('annual')"><b>年租套餐</b><small>支付 10 个月 · 使用 12 个月</small><em>赠送 2 个月</em></button>
   <button type="button" class="plan-term" data-term="lifetime" onclick="selectUpgradeTerm('lifetime')"><b>永久使用权</b><small>一次性买断</small></button>
  </div>
  <div id="plan-monthly-panel" class="plan-tier-grid">
   ${Object.entries(quotaPlanCatalog).map(([key,p])=>`<button type="button" class="plan-tier ${key==='STARTER'?'selected':''}" data-tier="${key}" onclick="selectUpgradeTier('${key}')"><img class="plan-tier-logo" src="/static/assets/plan-${key.toLowerCase()}.png" alt="${key} plan logo"><span class="plan-tier-desc">${p.tagline}</span><span class="plan-tier-divider"></span><span class="plan-tier-quota"><b>${p.telegram}</b><small>Telegram 账号</small></span><span class="plan-tier-quota"><b>${p.employees}</b><small>员工账号</small></span><span class="plan-tier-quota"><b>${p.admins}</b><small>管理员账号</small></span><span class="plan-price">$${p.monthly.toLocaleString('en-US')}<small>/ 月</small></span><span class="plan-tier-choose">选择此套餐 →</span></button>`).join('')}
  </div>
  <div class="plan-monthly-cta"><div class="plan-monthly-summary"><b id="monthly-tier-title">STARTER 套餐</b><span id="monthly-tier-detail">Telegram 5 个 · 员工 5 个 · 管理员 1 个</span><br><span id="monthly-tier-price">$100 USD / month · 按月订阅</span></div><button type="button" onclick="requestUpgradeContact('monthly')">咨询并申请月租套餐 →</button></div>
  <div id="plan-annual-panel" class="plan-annual-panel hidden"><div class="annual-save">ANNUAL PLAN · SAVE 2 MONTHS</div><h3>年租套餐 · 使用 12 个月</h3><p>年租费用按对应月租套餐的 10 个月计算，即支付 10 个月费用，享受完整 12 个月使用期限。</p><div class="annual-tier-row">${Object.keys(quotaPlanCatalog).map(key=>`<button type="button" class="annual-tier ${key==='STARTER'?'selected':''}" data-tier="${key}" onclick="selectUpgradeTier('${key}')">${key}</button>`).join('')}</div><div id="annual-tier-detail" class="annual-tier-detail"></div><button type="button" class="plan-primary" onclick="requestUpgradeContact('annual')">联系超级管理员办理年租套餐 <span>→</span></button></div>
  <div id="plan-lifetime-panel" class="plan-lifetime-panel hidden"><div class="lifetime-icon">♛</div><h3>永久使用权买断</h3><p>永久使用权属于单独授权方案，需要由 X-WALLET 超级管理员核实需求并办理。</p><button type="button" class="plan-primary" onclick="requestUpgradeContact('lifetime')">联系超级管理员购买永久套餐 <span>→</span></button></div>
  <div class="plan-upgrade-foot"><span>SECURE ACCOUNT & QUOTA MANAGEMENT</span><span>套餐额度由 X-WALLET 超级管理员统一配置</span></div>
 </div>`;
}
function updateUpgradeTierDetails(){
 const p=quotaPlanCatalog[selectedUpgradeTier]||quotaPlanCatalog.STARTER;
 const text=`${selectedUpgradeTier} · Telegram 个人账号 ${p.telegram} 个 · 员工账号 ${p.employees} 个 · 管理员账号 ${p.admins} 个`;
 const detail=$('annual-tier-detail');if(detail)detail.innerHTML=`<div class="plan-price"><span class="old-price"><s>$${p.annualOriginal.toLocaleString('en-US')}</s></span> $${p.annual.toLocaleString('en-US')} <small>USD / 12 months</small></div><div class="muted">原价 $${p.annualOriginal.toLocaleString('en-US')} · 优惠价 $${p.annual.toLocaleString('en-US')} · 节省 $${(p.annualOriginal-p.annual).toLocaleString('en-US')} · 赠送 2 个月</div><div class="muted">${text}</div>`;
 const monthlyTitle=$('monthly-tier-title');if(monthlyTitle)monthlyTitle.textContent=selectedUpgradeTier+' 套餐';
 const monthlyDetail=$('monthly-tier-detail');if(monthlyDetail)monthlyDetail.textContent=`Telegram ${p.telegram} 个 · 员工 ${p.employees} 个 · 管理员 ${p.admins} 个`;
 const monthlyPrice=$('monthly-tier-price');if(monthlyPrice)monthlyPrice.textContent=`$${p.monthly.toLocaleString('en-US')} USD / month · 月租套餐`;
}
function selectUpgradeTerm(term){
 selectedUpgradeTerm=term;
 document.querySelectorAll('.plan-term').forEach(b=>b.classList.toggle('active',b.dataset.term===term));
 $('plan-monthly-panel')?.classList.toggle('hidden',term!=='monthly');
 $('plan-annual-panel')?.classList.toggle('hidden',term!=='annual');
 $('plan-lifetime-panel')?.classList.toggle('hidden',term!=='lifetime');
}
function selectUpgradeTier(tier){
 if(!quotaPlanCatalog[tier])return;
 selectedUpgradeTier=tier;
 document.querySelectorAll('.plan-tier,.annual-tier').forEach(b=>b.classList.toggle('selected',b.dataset.tier===tier));
 updateUpgradeTierDetails();
}
function requestUpgradeContact(term){
 const selectedTerm=term||selectedUpgradeTerm;
 if(selectedTerm==='lifetime'){openUpgradeContact('永久使用权买断','永久套餐');return;}
 const p=quotaPlanCatalog[selectedUpgradeTier]||quotaPlanCatalog.STARTER;
 const termLabel=selectedTerm==='annual'?'年租套餐（支付 10 个月费用，使用 12 个月）':'月租套餐';
 const priceLabel=selectedTerm==='annual'?`USD $${p.annual.toLocaleString('en-US')}（原价 $${p.annualOriginal.toLocaleString('en-US')}，节省 $${(p.annualOriginal-p.annual).toLocaleString('en-US')}）`:`USD $${p.monthly.toLocaleString('en-US')} / 月`;
 openUpgradeContact(termLabel,`${selectedUpgradeTier}：${priceLabel}；Telegram ${p.telegram} 个 / 员工 ${p.employees} 个 / 管理员 ${p.admins} 个`);
}
function showQuotaUpgradeModal(kind,count,limit){
 const isEmployee=kind==='employee';
 const title=kind==='feature'?'当前套餐功能受限':(isEmployee?'员工账号额度已用完':'管理员账号额度已用完');
 const description=kind==='feature'?'STARTER 基础版不包含 IP 安全管理、员工离线通知及员工打卡管理。请选择 PROFESSIONAL 或 ENTERPRISE 以启用这些功能。':(isEmployee?`当前员工账号额度已全部使用（${count}/${limit}）。`:`当前管理员账号额度已全部使用（${count}/${limit}）。`);
 const extra=quotaPlanMarkup(kind,count,limit);
 showModal('X-WALLET 套餐升级中心',description,true,extra);
 $('modal-mark').classList.add('quota-mark-hidden');
 $('modal-message').classList.add('quota-message-hidden');
 $('modal-confirm').classList.add('hidden');
 $('modal-cancel').textContent='关闭';
 $('modal-cancel').onclick=closeModal;
 selectedUpgradeTerm='monthly';selectedUpgradeTier='STARTER';
 updateUpgradeTierDetails();
}
async function createUser(){
 const username=$('newuser').value.trim(), password=$('newpass').value, role=$('newrole').value, teamChoice=$('newteam').value, auto_team=teamChoice==='auto', team_id=(teamChoice&&teamChoice!=='auto'&&teamChoice!=='none')?Number(teamChoice):null; if(role==='admin'&&me.role!=='superadmin'&&!hasPermission('users.create_admin'))return showModal('需要超级管理员授权','请让超级管理员在该管理员的「设置权限」中开启「创建管理员」，然后刷新或重新登录。',true); const permissions=role==='admin'?Array.from(document.querySelectorAll('#new-admin-permissions input[type=checkbox]:checked')).map(x=>x.value):[];
  const telegram_account_limit=role==='admin'?Number($('new-telegram-limit')?.value||5):0;
  const employee_account_limit=role==='admin'?Number($('new-employee-limit')?.value||5):0;
  const admin_account_limit=role==='admin'?Number($('new-admin-limit')?.value||1):0;
  const admin_validity=role==='admin'&&me.role==='superadmin'?($('new-admin-validity')?.value||'1m'):null;
  const admin_expires_at=role==='admin'&&me.role==='superadmin'&&$('new-admin-expires-at')?.value?new Date($('new-admin-expires-at').value).toISOString():null;
  const admin_plan_tier=role==='admin'&&me.role==='superadmin'?($('new-admin-tier')?.value||'PROFESSIONAL'):null;
 if(!username)return showModal('请填写用户名','用户名不能为空。',true);
 const existing=(window.xwalletAdminUsers||[]).find(u=>!u.deleted&&String(u.username).toLowerCase()===username.toLowerCase());if(existing)return showModal('用户名已存在',`账号 ${username} 已经存在（用户名不区分大小写）。请换一个新的用户名再创建。`,true);
 if(password.length<10)return showModal('初始密码不符合要求','为了账号安全，员工初始密码必须至少 10 位。',true);
 try{
  const d=await api('/admin/users',{method:'POST',body:JSON.stringify({username,password,role,team_id,auto_team,permissions,telegram_account_limit,employee_account_limit,admin_account_limit,admin_validity,admin_expires_at,admin_plan_tier})});
  $('newuser').value='';$('newpass').value='';
  showModal('账号创建成功',`${roleLabel(d.role)} account ${d.username} created.`,false,
   `<div class="modal-linkrow"><input id="created-login-url" readonly value="${esc(d.login_url)}"><button onclick="copyCreatedLink()">Copy link</button></div><div class="modal-note">The link pre-fills the username only. The employee must still enter their password. To use a branded domain, set APP_BASE_URL to your own domain in the hosting variables.</div>`);
  loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));
 }catch(e){const q=String(e.message||'').match(/XWALLET_QUOTA:(employee|admin):(\d+):(\d+)/);if(q)showQuotaUpgradeModal(q[1],q[2],q[3]);else showModal('创建账号失败',e.message,true)}
}
async function createTeam(){
 const name=$('teamname').value.trim();if(!name)return showModal('请填写团队名称','团队名称不能为空。',true);
 try{await api('/admin/teams',{method:'POST',body:JSON.stringify({name})});$('teamname').value='';loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('团队创建成功',`团队「${name}」已创建。现在可以在创建员工时选择该团队。`)}
 catch(e){showModal('创建团队失败',e.message,true)}
}
function copyCreatedLink(){const el=$('created-login-url');if(!el)return;el.select();document.execCommand('copy');showModal('已复制登录链接','请将链接发送给对应员工。')}
let centeredConfirmResolver=null;
function askCenteredConfirm(title,message){
 return new Promise(resolve=>{
  centeredConfirmResolver=resolve;
  $('modal-title').textContent=title;$('modal-message').textContent=message;$('modal-extra').innerHTML='';
  $('modal-mark').textContent='!';$('modal-mark').classList.add('error');
  $('modal-cancel').textContent='取消';$('modal-cancel').onclick=()=>finishCenteredConfirm(false);
  $('modal-confirm').textContent='确定';$('modal-confirm').onclick=()=>finishCenteredConfirm(true);
  $('appmodal').classList.remove('hidden');
 });
}
function finishCenteredConfirm(result){
 const resolve=centeredConfirmResolver;centeredConfirmResolver=null;
 $('appmodal').classList.add('hidden');$('modal-extra').innerHTML='';
 $('modal-cancel').textContent='关闭';$('modal-cancel').onclick=closeModal;
 $('modal-confirm').textContent='确定';$('modal-confirm').onclick=closeModal;
 if(resolve)resolve(!!result);
}
function showModal(title,message,isError=false,extra=''){
 $('modal-title').textContent=title;$('modal-message').textContent=message;$('modal-extra').innerHTML=extra;
 $('modal-mark').textContent=isError?'!':'✓';$('modal-mark').classList.toggle('error',isError);
 $('modal-confirm').textContent='确定';$('modal-confirm').onclick=closeModal;
 $('appmodal').classList.remove('hidden');
}
function closeModal(){if(centeredConfirmResolver){finishCenteredConfirm(false);return;}$('appmodal').classList.add('hidden');$('modal-extra').innerHTML='';$('modal-cancel').textContent='关闭';$('modal-cancel').onclick=closeModal;$('modal-confirm').textContent='确定';$('modal-confirm').onclick=closeModal;$('modal-confirm').classList.remove('hidden');$('modal-mark').classList.remove('quota-mark-hidden');$('modal-message').classList.remove('quota-message-hidden');}

function jumpToEmployeeAccount(userId){
 if(!userId)return;
 const row=$('user-account-'+userId);
 if(!row)return;
 const listPanel=$('employee-list-collapse');if(listPanel)listPanel.open=true;
 row.scrollIntoView({behavior:'smooth',block:'center'});
 row.classList.add('employee-account-highlight');
 setTimeout(()=>row.classList.remove('employee-account-highlight'),1800);
}
function employeeAccountJumpOptions(users){
 const all=(users||[]).filter(u=>!u.deleted);
 return '<option value="">快速查找员工账号（用户名 / User ID）</option>'+all.map(u=>`<option value="${u.id}">${esc(u.username)} · ${roleLabel(u.role)} · ${u.active?'Active':'Disabled'} · ID ${esc(u.public_id||'------')}</option>`).join('');
}
function employeeOptions(users, placeholder){
 const eligible=(users||[]).filter(u=>u.active&&!u.deleted&&['employee','chatting','finding','online_service'].includes(u.role));
 return `<option value="">${placeholder}</option>`+eligible.map(u=>`<option value="${u.id}">${esc(u.username)} · ${esc(u.role)} · User ID ${esc(u.public_id||'------')}</option>`).join('');
}
function populateEmployeeIPUserSelector(users){
 const panel=$('employee-ip-security');if(panel)panel.classList.toggle('hidden',me?.role!=='superadmin');
 const el=$('ip-rule-user');if(!el)return;const old=el.value;
 const eligible=(users||[]).filter(u=>u.active&&!u.deleted&&['employee','chatting','finding','online_service'].includes(u.role));
 el.innerHTML='<option value="">选择员工账号</option>'+eligible.map(u=>`<option value="${u.id}">${esc(u.username)} · User ID ${esc(u.public_id||'------')}</option>`).join('');
 if(old&&eligible.some(u=>String(u.id)===old))el.value=old;
}
async function loadEmployeeIPRules(){
 if(me?.role!=='superadmin')return;
 const rows=await api('/admin/employee-ip-rules');
 const target=$('employee-ip-rule-list');if(!target)return;
 target.innerHTML=rows.length?rows.map(r=>`<div class="row" style="justify-content:space-between;gap:8px;padding:7px 0;border-bottom:1px solid var(--border,#334155)"><span><b>${esc(r.username)}</b> · <span style="color:${r.rule_type==='allow'?'#22c55e':'#ef4444'}">${r.rule_type==='allow'?'白名单':'黑名单'}</span> · <code>${esc(r.ip_address)}</code>${r.note?' · '+esc(r.note):''}</span><button class="danger" onclick="deleteEmployeeIPRule(${r.id})">删除</button></div>`).join(''):'暂无 IP 规则';
}
async function addEmployeeIPRule(){
 const userId=$('ip-rule-user')?.value, ip=$('ip-rule-address')?.value.trim(), type=$('ip-rule-type')?.value||'allow', note=$('ip-rule-note')?.value.trim()||'';
 if(!userId||!ip)return showModal('信息不完整','请选择员工并填写 IP 地址。',true);
 try{await api('/admin/employee-ip-rules',{method:'POST',body:JSON.stringify({user_id:Number(userId),ip_address:ip,rule_type:type,note})});$('ip-rule-address').value='';$('ip-rule-note').value='';await loadEmployeeIPRules();showModal('IP 规则已保存',type==='allow'?'该 IP 已加入员工白名单。若同一 IP 同时存在黑名单规则，白名单优先；员工可立即恢复访问。':'该员工从该 IP 发起的登录及后续 API 请求将立即被拒绝；已登录会话也会在下一次请求时被拦截。');}
 catch(e){showModal('保存失败',e.message,true)}
}
async function deleteEmployeeIPRule(id){
 try{await api('/admin/employee-ip-rules/'+id,{method:'DELETE'});await loadEmployeeIPRules();}
 catch(e){showModal('删除失败',e.message,true)}
}
function populateTelegramEmployeeSelectors(users, accounts){
 const activeUsers=(users||[]).filter(u=>u.active&&!u.deleted&&['employee','chatting','finding','online_service'].includes(u.role));
 [['new-tg-owner','连接后绑定到员工（可选）'],['telegram-owner-filter','全部员工账号'],['telegram-owner-select','选择要绑定的员工账号']].forEach(([id,label])=>{
  const el=$(id);if(!el)return;const old=el.value;el.innerHTML=employeeOptions(activeUsers,label);if(old)el.value=old;
 });
 // The customer lookup selector must list only employees who actually own a live Telegram account.
 const linkedIds=new Set((accounts||[]).filter(a=>!a.deleted&&a.assigned_user_id!=null).map(a=>String(Number(a.assigned_user_id))));
 const linkedUsers=activeUsers.filter(u=>linkedIds.has(String(Number(u.id))));
 const lookup=$('customer-employee-filter');
 if(lookup){const old=lookup.value;lookup.innerHTML=employeeOptions(linkedUsers,'按员工查找 Telegram 账号');if(old&&linkedUsers.some(u=>String(u.id)===old))lookup.value=old;else lookup.value='';}
}
function filterTelegramAccountsByOwner(userId){
 document.querySelectorAll('#accounts .account-card').forEach(card=>{
  const owner=card.dataset.ownerId||'';
  card.classList.toggle('hidden',!!userId&&owner!==String(userId));
 });
}
async function bindSelectedTelegramOwner(){
 const accountId=Number($('telegram-account-jump')?.value||0), userId=$('telegram-owner-select')?.value||'';
 if(!accountId)return showModal('请选择 Telegram 账号','先选择要绑定员工的 Telegram 账号。',true);
 try{await api('/admin/telegram/accounts/'+accountId+'/owner',{method:'PUT',body:JSON.stringify({user_id:userId||null})});const account=(window.xwalletTelegramAccounts||[]).find(a=>String(a.id)===String(accountId));if(account){account.assigned_user_id=userId?Number(userId):null;account.assigned_username=userId?($('telegram-owner-select').selectedOptions[0]?.textContent.split(' · ')[0]||''):'Unassigned';}showModal('Telegram 员工绑定已更新',userId?'已将该 Telegram 账号绑定到所选员工。':'已解除该 Telegram 账号的员工绑定。');loadAdmin().catch(err=>console.warn('Admin panel refresh failed:',err));}
 catch(e){showModal('绑定员工失败',e.message,true)}
}
function selectTelegramByEmployee(userId){
 const selector=$('customer-account-filter');
 if(!userId){if(selector)selector.value='';$('customers').innerHTML='<p class="muted">请选择一个已绑定 Telegram 账号的员工。</p>';return;}
 const matches=(window.xwalletTelegramAccounts||[]).filter(a=>!a.deleted&&Number(a.assigned_user_id)===Number(userId)).sort((a,b)=>Number(a.id)-Number(b.id));
 if(!matches.length){if(selector)selector.value='';$('customers').innerHTML='<p class="muted">该员工目前没有已连接的 Telegram 账号。请检查「Telegram 连接账号」中的员工绑定。</p>';return;}
 // Select the first connected account owned by this employee; do not compare public User ID with the internal database ID.
 if(selector){selector.value=String(matches[0].id);if(selector.value!==String(matches[0].id)){showModal('账号列表尚未刷新','请刷新管理数据后再选择该员工。',true);return;}}
 loadAdminCustomers();
}
function applyAdminPlanFeatureLocks(){
 const starter=me?.role==='admin'&&(me?.plan_tier||'PROFESSIONAL').toUpperCase()==='STARTER';
 [['offline-alert-card','员工离线通知'],['attendance-bot-card','员工打卡管理']].forEach(([id,label])=>{
  const card=$(id);if(!card)return;
  card.classList.toggle('plan-feature-locked',starter);
  card.querySelectorAll('input,textarea,select,button').forEach(el=>{el.disabled=starter;});
  let overlay=card.querySelector('.plan-feature-lock-overlay');
  if(starter&&!overlay){overlay=document.createElement('div');overlay.className='plan-feature-lock-overlay';overlay.innerHTML=`<div class="lock-panel"><b>${label} · 当前套餐未开放</b><span>STARTER 基础版不包含此功能。升级至 PROFESSIONAL 或 ENTERPRISE 后即可使用。</span><button type="button" class="plan-primary">查看升级套餐 →</button></div>`;overlay.addEventListener('click',()=>showQuotaUpgradeModal('feature',0,0));card.appendChild(overlay);}
  if(starter&&overlay)overlay.querySelectorAll('button').forEach(btn=>btn.disabled=false);
  if(!starter&&overlay)overlay.remove();
 });
}
let adminLoadInFlight=null;
async function loadAdmin(){
 if(adminLoadInFlight)return adminLoadInFlight;
 adminLoadInFlight=(async()=>{
 setAdminStatus('正在读取管理后台数据…');
 applyAdminPlanFeatureLocks();
 if(['superadmin','admin'].includes(me?.role)){ $('offline-alert-card')?.classList.remove('hidden');$('attendance-bot-card')?.classList.remove('hidden');if(me.role==='superadmin'||(me.plan_tier||'PROFESSIONAL').toUpperCase()!=='STARTER'){loadOfflineAlertConfig().catch(err=>console.warn('Alert settings load failed:',err));loadAttendanceBotConfig().catch(err=>console.warn('Attendance bot settings load failed:',err));}} else{$('offline-alert-card')?.classList.add('hidden');$('attendance-bot-card')?.classList.add('hidden');} if(['superadmin','admin'].includes(me?.role)){loadUpgradeContact().catch(err=>console.warn('Upgrade contact load failed:',err));} if(me?.role==='superadmin'){$('upgrade-contact-card')?.classList.remove('hidden');}else{$('upgrade-contact-card')?.classList.add('hidden');}
 const specs=[['员工账号','/admin/users'],['团队列表','/admin/teams'],['Telegram 连接账号','/admin/telegram/accounts']];
 if(hasPermission('stats.view')){specs.push(['统计数据','/admin/stats'],['系统诊断','/admin/diagnostics']);}
 const settled=await Promise.allSettled(specs.map(x=>api(x[1]))); const data={}; const errors=[];
 settled.forEach((r,i)=>{if(r.status==='fulfilled')data[specs[i][0]]=r.value;else errors.push(`${specs[i][0]}：${r.reason.message}`)});
 window.xwalletTelegramAccounts=data['Telegram 连接账号']||[];
 ensureTopTelegramAccountSelector().catch(err=>console.warn('Top account selector refresh failed:',err.message));
 const connectedTelegramCount=window.xwalletTelegramAccounts.filter(a=>!a.deleted&&a.status==='connected').length;
 const connectedCountNode=$('telegram-connected-count');if(connectedCountNode)connectedCountNode.textContent='已连接成功：'+connectedTelegramCount+' 个';
 populateTelegramEmployeeSelectors(data['员工账号']||[],data['Telegram 连接账号']||[]);
 populateEmployeeIPUserSelector(data['员工账号']||[]);
 if(me?.role==='superadmin')loadEmployeeIPRules().catch(err=>console.warn('Employee IP rules load failed:',err));
 if(data['统计数据']){renderStaffMonitor(data['统计数据']);if(me.role==='superadmin'||(me.plan_tier||'PROFESSIONAL').toUpperCase()!=='STARTER')loadAttendanceRecords().catch(err=>console.warn('Attendance records refresh failed:',err));}
 if(data['系统诊断']){const d=data['系统诊断'];setAdminStatus(`数据库：${d.database}\nTelegram API：${d.telegram_api_configured?'已配置':'未配置'}\nSession 加密：${d.session_encryption_configured?'已配置':'未配置'}\nTelegram 账号：${d.telegram_accounts_connected}/${d.telegram_accounts_total} 已连接`,d.database==='connected');}
 if(data['团队列表']){
  const teams=data['团队列表'];
  $('teams').innerHTML=teams.map(t=>`<div class="team-row"><b>${esc(t.name)}</b><span class="muted">Team ID: ${t.id}</span></div>`).join('')||'<p class="muted">暂无团队</p>';
  $('newteam').innerHTML='<option value="auto">自动匹配团队</option><option value="none">不加入团队</option>'+teams.map(t=>`<option value="${t.id}">${esc(t.name)}</option>`).join('');updateNewRolePermissions();
 }
 if(data['员工账号']){window.xwalletAdminUsers=data['员工账号'];const employeeJump=$('employee-account-jump');if(employeeJump){const previous=employeeJump.value;employeeJump.innerHTML=employeeAccountJumpOptions(data['员工账号']);if(previous)employeeJump.value=previous;}$('users').innerHTML=data['员工账号'].filter(u=>!u.deleted).map(u=>{const canManageTarget=u.role!=='superadmin'&&(me.role==='superadmin'||u.role!=='admin');return `<div class="user-line" id="user-account-${u.id}"><b>${esc(u.username)}</b> · ${roleLabel(u.role)} · ${u.active?'Active':'Disabled'} · User ID ${u.public_id||'------'} · 2FA ${u.totp_enabled?'Enabled':'Not bound'} · Team ${u.team_id??'--'}${u.role==='admin'?` · ${esc(u.plan_tier||'PROFESSIONAL')} · 到期：${esc(formatAdminExpiry(u.expires_at))}${u.expired_locked?' · 已到期锁定':''}`:''}${me.role==='superadmin'&&u.role==='admin'?` · Telegram ${u.telegram_accounts_created||0}/${u.telegram_account_limit||0} · Employees ${u.employees_created||0}/${u.employee_account_limit||0} · Admins ${u.admins_created||0}/${u.admin_account_limit===0?'∞':(u.admin_account_limit||0)}`:''}<div class="user-actions">${canManageTarget&&hasPermission('users.manage_status')?`<button onclick="toggleUser(${u.id},${!u.active})">${u.active?'禁用登录':'恢复账号'}</button>`:''}${canManageTarget&&hasPermission('users.reset_password')?`<button onclick="resetUserPassword(${u.id},'${esc(u.username)}')">Reset Password</button>`:''}${canManageTarget&&hasPermission('users.manage_team')?`<button onclick="changeUserTeam(${u.id},${u.team_id??'null'})">Change Team</button>`:''}${(me.role==='superadmin'||hasPermission('users.manage_2fa'))&& !((u.role==='admin'||u.role==='superadmin')&&me.role!=='superadmin')?`<button onclick="setupUser2FA(${u.id},'${esc(u.username)}')">${u.totp_enabled?'Rebind 2FA':'Set up 2FA'}</button>`:''}${me.role==='superadmin' && u.id!==me.id ? `<button class="secondary" onclick="resetUser2FA(${u.id},'${esc(u.username)}')">Reset 2FA</button>` : ''}${me.role==='superadmin'&&u.role==='admin'?`<button onclick="editAdminPermissions(${u.id},'${esc(u.username)}',${JSON.stringify(u.permissions||[]).replace(/"/g,"'")})">设置权限</button>`:''}${canManageTarget&&hasPermission('users.delete')&&!u.deleted?`<button class="danger" onclick="deleteUserAccount(${u.id},'${esc(u.username)}')">删除账号</button>`:''}${!u.deleted?`<button onclick="showLoginLink('${esc(u.username)}','${esc(u.role)}')">Login Link</button>`:''}</div></div>`}).join('')||'<p class="muted">No employee accounts</p>';const employeeCountNode=$('employee-list-count');if(employeeCountNode)employeeCountNode.textContent=data['员工账号'].filter(u=>!u.deleted).length+' 个账号'; }
 if(data['Telegram 连接账号']){
  const selector=$('customer-account-filter'), previous=selector.value;
  // Only current Telegram accounts are selectable here; archived history remains stored but is excluded from this customer selector.
  const currentCustomerAccounts=data['Telegram 连接账号'].filter(a=>!a.deleted&&a.status!=='deleted');
  selector.innerHTML='<option value="">选择当前 Telegram 账号</option>'+currentCustomerAccounts.map(a=>`<option value="${a.id}">${esc(a.label)} · Account #${a.id}${a.assigned_username?' · '+esc(a.assigned_username):' · 未绑定员工'}</option>`).join('');
  if(previous && currentCustomerAccounts.some(a=>String(a.id)===previous))selector.value=previous;
  else if(currentCustomerAccounts.length)selector.value=String(currentCustomerAccounts[0].id);
  else selector.value='';
  const employeeFilter=$('customer-employee-filter');if(employeeFilter&&employeeFilter.value){const linked=data['Telegram 连接账号'].find(a=>String(a.assigned_user_id||'')===employeeFilter.value);if(linked)selector.value=String(linked.id);}
  loadAdminCustomers().catch(err=>console.warn('Customer list refresh failed:',err));
 }
 if(data['Telegram 连接账号']){
  const jump=$('telegram-account-jump');if(jump){const oldJump=jump.value;jump.innerHTML='<option value="">快速选择 Telegram 账号</option>'+data['Telegram 连接账号'].filter(a=>!a.deleted).map(a=>`<option value="${a.id}">${esc(a.label)} · #${a.id}</option>`).join('');if(oldJump)jump.value=oldJump;}
  $('accounts').innerHTML=data['Telegram 连接账号'].filter(a=>!a.deleted).map(a=>`<div class="account-card" data-owner-id="${a.assigned_user_id||''}" id="tg-account-card-${a.id}"><b>Telegram Account #${a.id}</b><div class="meta">Assigned employee: <b>${esc(a.assigned_username||'Unassigned')}</b></div><div class="telegram-account-profile"><img id="tg-account-avatar-${a.id}" src="/static/logos/telegram.svg" alt="Telegram account avatar"><div class="profile-lines"><b id="tg-account-name-${a.id}">${esc(a.label)}</b><div class="meta" id="tg-account-details-${a.id}">Phone: ${esc(a.phone_masked)} · Loading Telegram profile…</div></div></div><div class="meta">Status: <span class="account-status ${a.status==='connected'?'':'offline'}">${esc(a.status)}</span><br>Synced customers: <span id="tg-account-customer-count-${a.id}">${a.customer_count??0}</span><br>Assigned customers: <b id="tg-account-assigned-count-${a.id}">${a.assigned_customer_count??0}</b> · Unassigned: <b id="tg-account-unassigned-count-${a.id}">${a.unassigned_customer_count??0}</b><br>Connected: ${formatMyanmar(a.created_at)}</div><div class="account-actions">${hasPermission('telegram.sync')?`<button onclick="syncTelegramAccount(${a.id},this)" ${a.status==='connected'?'':'disabled'}>Sync all chats</button>`:''}${['telegram.connect','telegram.sync'].some(hasPermission)?`<button class="secondary" onclick="loadTelegramAccountProfile(${a.id},true)" ${a.status==='connected'?'':'disabled'}>Refresh profile</button>`:''}${hasPermission('telegram.connect')?`<button class="secondary" onclick="reconnectTelegramAccount(${a.id},'${esc(a.label)}')">重新连接</button><button class="secondary" onclick="disconnectTelegramAccount(${a.id},'${esc(a.label)}')">取消连接</button>`:''}${me?.role==='superadmin'?`<button class="danger" onclick="deleteTelegramAccount(${a.id},'${esc(a.label)}')">永久删除账号</button>`:''}</div></div>`).join('')||'<p class="muted">No active Telegram personal accounts. Archived customer history remains available below.</p>';const telegramListCountNode=$('telegram-list-count');if(telegramListCountNode)telegramListCountNode.textContent=data['Telegram 连接账号'].filter(a=>!a.deleted).length+' 个账号';
  filterTelegramAccountsByOwner($('telegram-owner-filter')?.value||'');
  const selectedAccount=data['Telegram 连接账号'].find(a=>String(a.id)===String($('telegram-account-jump')?.value||''));
  if(selectedAccount&&$('telegram-owner-select'))$('telegram-owner-select').value=selectedAccount.assigned_user_id?String(selectedAccount.assigned_user_id):'';
  if(selectedAccount&&$('customer-employee-filter'))$('customer-employee-filter').value=selectedAccount.assigned_user_id?String(selectedAccount.assigned_user_id):'';
  // Do not fire 20–30 Telegram profile/photo requests simultaneously.
  loadTelegramAccountProfiles(data['Telegram 连接账号']).catch(err=>console.warn('Telegram profile queue failed:',err));
  watchTelegramStartupSync().catch(err=>console.warn('Telegram initial sync monitor failed:',err));
 }
 if(errors.length){
  const visibleErrors=errors.filter(message=>!/HTTP 403.*Missing administrator permission/i.test(message));
  if(visibleErrors.length)setAdminStatus('部分管理接口请求失败：\n'+visibleErrors.join('\n'));
  else $('adminstatus').classList.add('hidden');
 }else if(!data['系统诊断']){$('adminstatus').classList.add('hidden');}
return data;
 })();
 try{return await adminLoadInFlight;}finally{adminLoadInFlight=null;}
}
async function loadOfflineAlertConfig(){
 const card=$('offline-alert-card');if(!card||!['superadmin','admin'].includes(me?.role))return;
 const cfg=await api('/admin/alerts/offline-config');
 $('offline-alert-enabled').checked=!!cfg.enabled;
 $('offline-chat-ids').value=(cfg.chat_ids||[]).join('\n');
 const legacyWarning=$('offline-legacy-warning');if(legacyWarning)legacyWarning.textContent=cfg.ignored_private_recipient_count?`已安全忽略 ${cfg.ignored_private_recipient_count} 个旧私人 ID；它们仍可在打卡员工对照表中独立管理。请保存本设置以清理旧接收目标。`:'';
 $('offline-bot-token-status').textContent=cfg.bot_token_configured?'Bot Token 已安全保存（不会再次显示明文）':'尚未配置 Bot Token';
 $('offline-bot-token').placeholder=cfg.bot_token_configured?'已配置 Token；留空保持不变':'粘贴 Telegram Bot Token';
}
async function saveOfflineAlertConfig(button){
 const old=button?.textContent;if(button){button.disabled=true;button.textContent='保存中…'}
 try{
  const ids=$('offline-chat-ids').value.split(/[\n,;]+/).map(v=>v.trim()).filter(Boolean);
  const result=await api('/admin/alerts/offline-config',{method:'PUT',body:JSON.stringify({bot_token:$('offline-bot-token').value.trim(),chat_ids:ids,enabled:$('offline-alert-enabled').checked})});
  $('offline-bot-token').value='';$('offline-bot-token-status').textContent=result.bot_token_configured?'Bot Token 已安全保存（不会再次显示明文）':'尚未配置 Bot Token';
  $('offline-bot-token').placeholder=result.bot_token_configured?'已配置 Token；留空保持不变':'粘贴 Telegram Bot Token';
  showModal('离线通知设置已保存','Recipients: '+result.chat_ids.length+' · Monitoring: 20:45–09:30 Myanmar Time · Trigger: offline over 15 minutes.');
 }catch(e){showModal('保存通知设置失败',e.message,true)}
 finally{if(button){button.disabled=false;button.textContent=old||'保存通知设置'}}
}
async function testOfflineAlert(button){
 const old=button?.textContent;if(button){button.disabled=true;button.textContent='发送中…'}
 try{const result=await api('/admin/alerts/offline-test',{method:'POST'});const failed=(result.results||[]).filter(x=>!x.ok);if(failed.length)showModal('群组测试通知部分失败',failed.map(x=>`${x.chat_id}: ${x.error}`).join('\n'),true);else showModal('测试通知已发送',`成功发送到 ${result.results?.length||0} 个通知群组。`)}
 catch(e){showModal('测试通知失败',e.message,true)}finally{if(button){button.disabled=false;button.textContent=old||'发送测试通知'}}
}
async function reconnectTelegramAccount(id,label){
 if(!confirm(`重新连接 Telegram Account #${id}（${label}）吗？\n\n将尝试恢复数据库中已保存的授权会话，不会删除客户或聊天记录。`))return;
 try{
  await api('/admin/telegram/accounts/'+id+'/reconnect',{method:'POST'});
  showModal('Telegram 账号已重新连接',`Account #${id} 已恢复连接。`);
  await loadAdmin();
 }catch(e){showModal('重新连接失败',e.message,true)}
}
async function disconnectTelegramAccount(id,label){
 if(!confirm(`确定取消连接 Telegram Account #${id}（${label}）吗？\n\n只会断开授权会话，客户、聊天记录和资料都会保留。`))return;
 try{await api('/admin/telegram/accounts/'+id+'/disconnect',{method:'POST'});showModal('Telegram 账号已取消连接',`Account #${id} 已断开。客户资料和聊天历史保持不变。`);await loadAdmin()}
 catch(e){showModal('取消连接失败',e.message,true)}
}
async function deleteTelegramAccount(id,label){
 if(!confirm(`确认永久删除 Telegram Account #${id}（${label}）的连接凭据吗？\n\nTelegram Session 将被清除，账号卡片会从活动列表消失。客户资料、头像文件、聊天记录、标签、分配历史和业务记录都会保留在历史归档中。此操作不能撤销。`))return;
 try{const result=await api('/admin/telegram/accounts/'+id,{method:'DELETE'});showModal('账号连接凭据已永久删除',`Account #${id} 已归档。历史客户和聊天记录仍保留，可在客户账号筛选器中选择“历史归档”查看。`);await loadAdmin()}
 catch(e){showModal('删除账号失败',e.message,true)}
}

async function loadAttendanceBotConfig(){
 const card=$('attendance-bot-card');if(!card||!['superadmin','admin'].includes(me?.role))return;
 const [cfg,users]=await Promise.all([api('/admin/attendance/config'),api('/admin/users')]);
 $('attendance-bot-enabled').checked=!!cfg.enabled;$('attendance-bot-id').value=cfg.bot_id||'';$('attendance-group-id').value=cfg.group_chat_id||'';
 $('attendance-bot-token-status').textContent=cfg.bot_token_configured?'Attendance Bot Token 已加密保存（不会再次显示明文）':'尚未配置外部 Bot A Token（仅记录，不参与轮询）';
 $('attendance-bot-token').placeholder=cfg.bot_token_configured?'已配置 Token；留空保持不变':'粘贴独立外部 Bot A Token（仅记录，不参与轮询）';
 $('attendance-employee-ids').value=(cfg.employees||[]).map(x=>`${x.username},${x.telegram_user_id}`).join('\n');
 window.xwalletAttendanceUsers=users;
}
async function saveAttendanceBotConfig(button){
 const old=button?.textContent;if(button){button.disabled=true;button.textContent='保存中…'}
 try{
  const users=window.xwalletAttendanceUsers||await api('/admin/users');
  const employees=[];const lines=$('attendance-employee-ids').value.split(/\n+/).map(x=>x.trim()).filter(Boolean);
  for(const line of lines){const parts=line.split(/[=,，;\t]+/).map(x=>x.trim());if(parts.length<2)throw Error('每行请按“员工用户名,Telegram User ID”填写。');const u=users.find(x=>x.username.toLowerCase()===parts[0].toLowerCase()&&!x.deleted);if(!u)throw Error('找不到员工账号：'+parts[0]);employees.push({user_id:u.id,telegram_user_id:parts[1]});}
  const result=await api('/admin/attendance/config',{method:'PUT',body:JSON.stringify({bot_token:$('attendance-bot-token').value.trim(),bot_id:$('attendance-bot-id').value.trim(),group_chat_id:$('attendance-group-id').value.trim(),enabled:$('attendance-bot-enabled').checked,employees})});
  $('attendance-bot-token').value='';$('attendance-bot-id').value=result.bot_id||$('attendance-bot-id').value;$('attendance-bot-token-status').textContent=result.bot_token_configured?'Attendance Bot Token 已加密保存（不会再次显示明文）':'尚未配置外部 Bot A Token（仅记录，不参与轮询）';
  showModal('打卡机器人设置已保存',`已绑定 ${result.employees} 名员工。员工在打卡群发送 /break 外出，发送 /back 返回。离线提醒阈值为 15 分钟。`);
 }catch(e){showModal('保存打卡设置失败',e.message,true)}finally{if(button){button.disabled=false;button.textContent=old||'保存打卡设置'}}
}

async function refreshAdminData(){
 showModal('正在刷新管理数据','正在读取统计摘要，请稍候…');
 const controller=new AbortController();
 const timeout=setTimeout(()=>controller.abort(),20000);
 try{
  const requests=[api('/admin/stats',{signal:controller.signal})];
  if(hasPermission('stats.view'))requests.push(api('/admin/diagnostics',{signal:controller.signal}));
  const results=await Promise.allSettled(requests);
  clearTimeout(timeout);
  const statsResult=results[0],diagResult=results[1];
  if(statsResult.status!=='fulfilled')throw statsResult.reason;
  const stats=statsResult.value,diag=diagResult?.status==='fulfilled'?diagResult.value:null;
  const tiles=[
   ['员工 / 管理员',stats.employees??0],
   ['在线成员',stats.online_members??stats.online_last_5m??0],
   ['处理中会话',stats.active_conversations??0],
   ['今日接待',stats.today_received??0],
   ['今日消息',stats.today_messages??0],
   ['Telegram 账号',stats.telegram_accounts??0]
  ];
  const markup='<div class="stats-modal-grid">'+tiles.map(([label,value])=>`<div class="stats-modal-tile"><span>${esc(label)}</span><b>${esc(value)}</b></div>`).join('')+'</div>'+
   (diag?`<p class="modal-note">Database: ${esc(diag.database)} · Telegram: ${diag.telegram_accounts_connected}/${diag.telegram_accounts_total} connected</p>`:'')+
   `<details><summary>查看完整统计数据</summary><pre class="stats-modal-json">${esc(JSON.stringify(stats,null,2))}</pre></details>`;
  showModal('管理数据已刷新','统计数据已更新。',false,markup);
  renderStaffMonitor(stats);
  // Refresh other admin panels independently; don't make the stats modal wait for avatars/history.
  loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));
 }catch(e){
  clearTimeout(timeout);
  const message=e.name==='AbortError'?'统计请求超过 20 秒仍未返回。请检查 Railway 数据库负载和服务日志。':e.message;
  showModal('刷新管理数据失败',message,true);
 }
}

function fmtDuration(seconds){if(seconds===null||seconds===undefined)return '--';seconds=Math.max(0,Number(seconds)||0);const h=Math.floor(seconds/3600),m=Math.floor((seconds%3600)/60);return h+'h '+m+'m'}
function renderStaffMonitor(data){
 staffCache=data.staff||[];
 $('today-received').textContent=data.today_received??0;
 $('active-conversations').textContent=data.active_conversations??0;
 $('online-members').textContent=data.online_members??data.online_last_5m??0;
 $('today-attendance-count').textContent=data.today_attendance_count??0;
 const sel=$('staff-filter'),prev=sel.value;
 sel.innerHTML='<option value="">'+(uiLanguage==='en'?'All Employees':'全部员工')+'</option>'+staffCache.map(u=>`<option value="${u.id}">${esc(u.username)}</option>`).join('');
 sel.value=prev;
 if(prev&&!staffCache.some(u=>String(u.id)===prev))sel.value='';
 filterStaffRows();
}
function filterStaffRows(){
 const filter=$('staff-filter'),body=$('staff-monitor-rows');if(!filter||!body)return;
 const id=filter.value,rows=staffCache.filter(u=>!id||String(u.id)===id);
 const total=(key)=>rows.reduce((sum,u)=>sum+Number(u[key]||0),0);
 $('staff-personal-received').textContent=total('today_received_members');
 $('staff-personal-active').textContent=total('active_conversations');
 $('staff-personal-online').textContent=total('online_members');
 $('staff-personal-online-detail').textContent=id?(rows[0]?.online?'当前员工在线':'当前员工离线'):'当前在线员工人数';
 $('staff-personal-attendance').textContent=total('today_attendance_count');
 const types=['Eat','Smoking','Pee','Tolied','Other'];
 const typeTotals=Object.fromEntries(types.map(t=>[t,rows.reduce((sum,u)=>sum+Number((u.today_attendance_types||{})[t]||0),0)]));
 $('staff-personal-attendance-detail').textContent=types.map(t=>`${t} ${typeTotals[t]}`).join(' · ');
 body.innerHTML=rows.map(u=>`<tr><td>${esc(u.username)} · ${esc(u.role)}</td><td><span class="presence-dot ${u.online?'online':''}"></span>${u.online?(uiLanguage==='en'?'Online':'在线'):(uiLanguage==='en'?'Offline':'离线')}</td><td>${esc(u.channel||'--')}</td><td>${formatMyanmar(u.login_at)}</td><td>${formatMyanmar(u.logout_at)}</td><td>${fmtDuration(u.online_seconds)}</td><td>${u.on_break?'Paused · '+esc(u.break_type||'Break'):(u.online?'--':fmtDuration(u.offline_seconds))}</td><td>${u.today_received_members??0}</td><td>${u.today_member_messages??0}</td><td>${u.today_sent_messages??0}</td><td>${formatMyanmar(u.created_at)}</td><td>${esc(u.created_by||'System')} / ${esc(u.last_operator||'System')} · ${esc(u.last_operation||'')}</td></tr>`).join('')||(uiLanguage==='en'?'<tr><td colspan="12">No employee or administrator records</td></tr>':'<tr><td colspan="12">暂无员工或管理员记录</td></tr>');
}
async function loadStaffMonitor(){try{const data=await api('/admin/stats');renderStaffMonitor(data)}catch(e){showModal('员工状态读取失败',e.message,true)}}
async function loadAttendanceRecords(button){const old=button?.textContent;if(button){button.disabled=true;button.textContent='刷新中…'}try{const userId=$('attendance-staff-filter')?.value||'';const data=await api('/admin/attendance/records'+(userId?'?user_id='+encodeURIComponent(userId):''));const sel=$('attendance-staff-filter'),previous=sel.value;sel.innerHTML='<option value="">全部员工</option>'+(data.employees||[]).map(u=>`<option value="${u.id}">${esc(u.username)}</option>`).join('');sel.value=previous;$('today-attendance-count').textContent=data.today_count??0;$('attendance-record-count').textContent='当前筛选打卡次数：'+(data.filtered_count??data.today_count??0);const counts=data.type_counts||{};for(const [key,id] of [['Eat','attendance-count-eat'],['Smoking','attendance-count-smoking'],['Pee','attendance-count-pee'],['Tolied','attendance-count-tolied'],['Other','attendance-count-other']]){const node=$(id);if(node)node.textContent=counts[key]??0;}$('attendance-record-rows').innerHTML=(data.records||[]).map(r=>`<tr><td>${esc(r.username)}</td><td><span class="attendance-type">${esc(r.break_type)}</span></td><td>${formatMyanmar(r.started_at)}</td><td>${r.duration_seconds==null?(r.returned_at?'--':'进行中'):fmtDuration(r.duration_seconds)}</td><td>${r.returned_at?formatMyanmar(r.returned_at):'--'}</td></tr>`).join('')||'<tr><td colspan="5">今日暂无打卡记录</td></tr>'}catch(e){showModal('打卡记录读取失败',e.message,true)}finally{if(button){button.disabled=false;button.textContent=old||'刷新员工打卡次数'}}}
function jumpTelegramAccount(id){if(!id)return;const listPanel=$('telegram-list-collapse');if(listPanel)listPanel.open=true;const card=$('tg-account-card-'+id);if(card)card.scrollIntoView({behavior:'smooth',block:'center'});const account=(window.xwalletTelegramAccounts||[]).find(a=>String(a.id)===String(id));if(account){if($('telegram-owner-select'))$('telegram-owner-select').value=account.assigned_user_id?String(account.assigned_user_id):'';if($('customer-employee-filter'))$('customer-employee-filter').value=account.assigned_user_id?String(account.assigned_user_id):'';}$('customer-account-filter').value=String(id);loadAdminCustomers()}
async function syncSelectedTelegramAccount(button){
 const selector=$('customer-account-filter');
 const id=Number(selector?.value||0);
 if(!id)return showModal('请选择账号','请先选择一个 Telegram 账号。',true);
 await syncTelegramAccount(id,button);
}
let telegramSyncWatchPromise=null;
async function watchTelegramStartupSync(){
 if(telegramSyncWatchPromise)return telegramSyncWatchPromise;
 telegramSyncWatchPromise=(async()=>{
  for(let attempt=0;attempt<180;attempt++){
   try{
    const state=await api('/admin/telegram/sync-status');
    const busy=(state.accounts||[]).some(a=>['queued','running'].includes(a.status));
    if(!state.restore_running&&!busy){
     const accounts=await api('/admin/telegram/accounts');
     accounts.forEach(a=>{const node=$('tg-account-customer-count-'+a.id);if(node)node.textContent=a.customer_count??0;const assigned=$('tg-account-assigned-count-'+a.id);if(assigned)assigned.textContent=a.assigned_customer_count??0;const unassigned=$('tg-account-unassigned-count-'+a.id);if(unassigned)unassigned.textContent=a.unassigned_customer_count??0;});
     await loadAdminCustomers();
     return;
    }
   }catch(e){console.warn('Telegram sync status:',e.message)}
   await new Promise(resolve=>setTimeout(resolve,5000));
  }
 })();
 try{return await telegramSyncWatchPromise;}finally{telegramSyncWatchPromise=null;}
}

const telegramProfileRequests = new Map();
async function loadTelegramAccountProfile(id, force=false){
 const key=String(id);
 if(!force && telegramProfileRequests.has(key))return telegramProfileRequests.get(key);
 const task=(async()=>{
  let lastError=null;
  for(let attempt=0;attempt<9;attempt++){
   try{
    const p=await api('/admin/telegram/accounts/'+id+'/profile'+(force?'?refresh=true':''));
    const name=p.name||'Telegram Account',nameEl=$('tg-account-name-'+id),detailsEl=$('tg-account-details-'+id);
    if(nameEl)nameEl.textContent=name;
    if(detailsEl)detailsEl.innerHTML=`Username: ${p.username?'@'+esc(p.username):'--'}<br>Phone: ${esc(p.phone||'--')}<br>Telegram ID: ${esc(p.id||'--')}`;
    if(p.avatar_available){
     const r=await fetch('/api/admin/telegram/accounts/'+id+'/avatar?v='+Date.now(),{headers:{Authorization:'Bearer '+token},cache:'no-store'});
     if(r.ok){const blob=await r.blob(),url=URL.createObjectURL(blob),avatar=$('tg-account-avatar-'+id);if(avatar){if(avatar.dataset.objectUrl)URL.revokeObjectURL(avatar.dataset.objectUrl);avatar.dataset.objectUrl=url;avatar.src=url;}}
    }
    if(window.xwalletProfileRetry)delete window.xwalletProfileRetry[key];
    return p;
   }catch(e){
    lastError=e;
    const transient=/HTTP (409|429|500|502|503|504)/.test(e.message||'');
    if(!transient||attempt===8)break;
    await new Promise(resolve=>setTimeout(resolve,Math.min(1000*(attempt+1),5000)));
   }
  }
  const el=$('tg-account-details-'+id);if(el)el.textContent='Telegram profile unavailable: '+(lastError?.message||'Unknown error');
  return null;
 })();
 telegramProfileRequests.set(key,task);
 try{return await task;}finally{if(telegramProfileRequests.get(key)===task)telegramProfileRequests.delete(key);}
}
async function loadTelegramAccountProfiles(accounts){
 const ids=(accounts||[]).filter(a=>!a.deleted&&a.status==='connected').map(a=>a.id);
 let cursor=0;
 const worker=async()=>{
  while(cursor<ids.length){
   const id=ids[cursor++];
   await loadTelegramAccountProfile(id);
   // Spread profile lookups over time; the backend also enforces a hard limit.
   await new Promise(resolve=>setTimeout(resolve,180));
  }
 };
 await Promise.all(Array.from({length:Math.min(3,ids.length)},()=>worker()));
}
async function syncTelegramAccount(id,button){
 const oldText=button?.textContent;
 if(button){button.disabled=true;button.textContent='Queued…'}
 try{
  const result=await api('/admin/telegram/accounts/'+id+'/sync',{method:'POST'});
  showModal('Telegram 同步任务已启动',`Account #${id} 的聊天列表和历史记录正在后台同步。此操作已快速返回，你可以继续使用管理后台；同步完成后重新选择该账号即可查看最新客户。`);
  loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));
 }catch(e){showModal('Telegram 同步失败',e.message,true)}
 finally{if(button){button.disabled=false;button.textContent=oldText||'Sync all chats'}}
}
function customerAssignAccountOptions(customerId){
 const customer=(window.xwalletAdminCustomerRows||[]).find(c=>Number(c.id)===Number(customerId));
 const options=(window.xwalletTelegramAccounts||[]).filter(a=>!a.deleted&&Number(a.id)===Number(customer?.account_id));
 const select=$('assign-account-'+customerId);
 if(!select)return;
 select.innerHTML='<option value="">Select customer Telegram account</option>'+options.map(a=>`<option value="${a.id}">${esc(a.label)} · Account #${a.id}</option>`).join('');
 if(options.length===1)select.value=String(options[0].id);
}
function customerAssignEmployeeChanged(customerId){customerAssignAccountOptions(customerId)}
function bulkAssignEmployeeChanged(){
 const select=$('bulk-employee-account');if(!select)return;
 const current=select.value;
 const customerAccountId=Number($('customer-account-filter')?.value||0);
 const options=(window.xwalletTelegramAccounts||[]).filter(a=>!a.deleted&&(!customerAccountId||Number(a.id)===customerAccountId));
 select.innerHTML='<option value="">Select Telegram account for these customers</option>'+options.map(a=>`<option value="${a.id}">${esc(a.label)} · Account #${a.id}</option>`).join('');
 if(current&&options.some(a=>String(a.id)===current))select.value=current;
 else if(options.length===1)select.value=String(options[0].id);
}
async function loadAdminCustomers(){
 const selector=$('customer-account-filter');if(!selector)return;
 const account=selector.value;
 if(!account){$('customers').innerHTML='<p class="muted">请先选择一个 Telegram 连接账号。</p>';return;}
 const linkedAccount=(window.xwalletTelegramAccounts||[]).find(a=>String(a.id)===String(account));
 if(linkedAccount&&$('customer-employee-filter'))$('customer-employee-filter').value=linkedAccount.assigned_user_id?String(linkedAccount.assigned_user_id):'';
 try{
  const data=await api('/admin/customers?account_id='+encodeURIComponent(account));
  const assignmentRoles=me?.role==='superadmin'?['employee','chatting','finding','online_service']:['employee','chatting','finding'];
  const employeeChoices=hasPermission('customers.assign')?(await api('/admin/users')).filter(u=>u.active && assignmentRoles.includes(u.role)):[];
  $('bulk-employee').innerHTML='<option value="">Select employee for bulk assignment</option>'+employeeChoices.map(u=>`<option value="${u.id}">${esc(u.username)} · User ID ${u.public_id||'------'} · ${u.role}</option>`).join('');$('bulk-employee').onchange=bulkAssignEmployeeChanged;if(!$('bulk-employee-account'))$('bulk-employee').insertAdjacentHTML('afterend','<select id="bulk-employee-account" aria-label="Employee bound Telegram account"><option value="">Select customer Telegram account</option></select>');bulkAssignEmployeeChanged();const batch=$('bulk-employee')?.closest('.batch-toolbar');if(batch)batch.classList.toggle('permission-hidden',!hasPermission('customers.assign'));const syncSelected=$('customer-account-filter')?.parentElement?.querySelector('button');if(syncSelected)syncSelected.classList.toggle('permission-hidden',!hasPermission('telegram.sync'));
  window.xwalletAdminCustomerRows=data;
  $('customers').innerHTML=data.map(c=>{
   const displayName=c.is_saved_messages?'Saved Messages':(c.name||(c.alias && !/^Customer-\d+/i.test(c.alias) && c.alias!=='@'+(c.telegram_username||'')?c.alias:'Telegram User'));
   const username=c.telegram_username?'@'+c.telegram_username:'';
   const assigned=(c.assigned_to||[]).map(a=>`${esc(a.username)} (User ID ${a.user_id})`).join(', ')||'Unassigned';
   const dialogBadge=c.is_saved_messages?' · Admin private':(c.is_archived?' · Archived':'');
   const assignmentControls=c.is_saved_messages?'<div class="muted">Saved Messages is shown only to the employee assigned to this Telegram account.</div>':(hasPermission('customers.assign')?`<div class="assign-actions"><select id="assign-${c.id}" onchange="customerAssignEmployeeChanged(${c.id})"><option value="">Select employee account</option>${employeeChoices.map(u=>`<option value="${u.id}">${esc(u.username)} · User ID ${u.public_id||'------'} · ${u.role}</option>`).join('')}</select><select id="assign-account-${c.id}"><option value="">Select customer Telegram account</option></select><button onclick="assignCustomer(${c.id})">Assign</button><button class="danger" onclick="revokeCustomer(${c.id})">Unassign</button></div>`:'');
   return `<div class="item admin-customer-row" data-customer-search="${esc([displayName,c.alias,c.telegram_username?'@'+c.telegram_username:'',c.phone].filter(Boolean).join(' ').toLowerCase())}"><div class="customer-row">${c.is_saved_messages?'':'<input class="customer-select customer-check" type="checkbox" value="'+c.id+'" onchange="updateSelectedCount()" aria-label="Select customer">'}<img id="customer-avatar-${c.id}" class="customer-avatar" alt="Telegram avatar" src="/static/logos/telegram.svg" style="cursor:zoom-in" onerror="this.onerror=null;this.src='/static/logos/telegram.svg'" onclick="openCustomerAvatar(event,${c.id})"><div><b>${esc(displayName)}</b> ${username?`· ${esc(username)}`:''}<span class="muted">${dialogBadge}</span><div class="muted">Phone: ${esc(c.phone||'--')} · Account #${c.account_id}</div><div class="muted">Assigned to: <b>${assigned}</b></div></div></div>${assignmentControls}</div>`;
  }).join('')||'<p class="muted">此 Telegram 账号目前没有客户。</p>';
  const selectAll=$('select-all-customers');if(selectAll)selectAll.checked=false;updateSelectedCount();
  filterAdminCustomerRows($('customer-name-search')?.value||'');
  for(let start=0;start<data.length;start+=6){
   await Promise.all(data.slice(start,start+6).map(async c=>{try{
    const r=await fetch('/api/admin/customers/'+c.id+'/avatar',{headers:{Authorization:'Bearer '+token},cache:'no-store'});
    if(!r.ok)throw new Error('HTTP '+r.status);
    const blob=await r.blob();
    if(!blob.type.startsWith('image/'))throw new Error('Avatar response is not an image');
    const url=URL.createObjectURL(blob),img=$('customer-avatar-'+c.id);
    if(img){img.onload=()=>URL.revokeObjectURL(url);img.onerror=()=>{URL.revokeObjectURL(url);img.onerror=null;img.src='/static/logos/telegram.svg'};img.src=url;}
   }catch(e){console.warn('avatar preview failed',c.id,e);const img=$('customer-avatar-'+c.id);if(img)img.src='/static/logos/telegram.svg'}}));
  }
 }catch(e){$('customers').innerHTML='<p class="muted">'+esc(e.message)+'</p>'}
}
function filterAdminCustomerRows(query){
 const needle=String(query||'').trim().toLowerCase();
 document.querySelectorAll('#customers .admin-customer-row').forEach(row=>{
  const haystack=(row.dataset.customerSearch||'').toLowerCase();
  row.style.display=!needle||haystack.includes(needle)?'':'none';
 });
}
async function toggleUser(id,active){try{await api('/admin/users/'+id+'?active='+active,{method:'PATCH'});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('账号状态已更新',active?'账号已恢复启用。':'账号已禁用。')}catch(e){showModal('操作失败',e.message,true)}}
function resetUserPassword(id,username){
 showModal('重置员工密码',`为 ${username} 设置新密码（至少 10 位）。`,false,'<label>新密码</label><input id="modal-new-password" type="password" minlength="10" autocomplete="new-password">');
 $('modal-confirm').textContent='保存密码';$('modal-confirm').onclick=async()=>{const password=$('modal-new-password').value;if(password.length<10)return showModal('密码不符合要求','新密码至少需要 10 位。',true);try{await api('/admin/users/'+id+'/password',{method:'POST',body:JSON.stringify({password})});showModal('密码已重置',`${username} 的登录密码已更新。`)}catch(e){showModal('重置失败',e.message,true)}};
}
async function changeUserTeam(id,current){
 try{const teams=await api('/admin/teams');if(!teams.length)return showModal('暂无团队','请先创建团队。',true);
  showModal('调整员工团队','请选择该员工所属的团队。',false,'<label>团队</label><select id="modal-team-select"><option value="">不加入团队</option>'+teams.map(t=>`<option value="${t.id}">${esc(t.name)}</option>`).join('')+'</select>');
  $('modal-team-select').value=current==='null'?'':String(current);
  $('modal-confirm').textContent='保存';$('modal-confirm').onclick=async()=>{const v=$('modal-team-select').value;try{await api('/admin/users/'+id+'/team',{method:'PATCH',body:JSON.stringify({team_id:v?Number(v):null})});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('团队已更新','员工团队归属已更新。')}catch(e){showModal('操作失败',e.message,true)}};
 }catch(e){showModal('读取团队失败',e.message,true)}
}
async function showLoginLink(username,role='chatting'){const path=(role==='admin'?'/admin-login/':(role==='finding'?'/finding/':(role==='online_service'?'/online-service/':'/login/')))+encodeURIComponent(username);let base='';try{base=(await api('/admin/app-url')).base_url||''}catch{}const url=base+path;showModal('Employee Login Link',`Account: ${username}`,false,`<div class="modal-linkrow"><input id="created-login-url" readonly value="${esc(url)}"><button onclick="copyCreatedLink()">Copy link</button></div><div class="modal-note">${base?'This link uses your configured branded domain.':'Set APP_BASE_URL to your own domain in hosting variables to create a full link without showing the hosting provider domain.'}</div>`)}
function selectedCustomerIds(){return Array.from(document.querySelectorAll('.customer-check:checked')).map(el=>Number(el.value)).filter(Number.isFinite)}
function updateSelectedCount(){const n=selectedCustomerIds().length;const count=$('selected-customer-count');if(count)count.textContent=n+' selected';const all=Array.from(document.querySelectorAll('.customer-check'));if($('select-all-customers'))$('select-all-customers').checked=all.length>0&&n===all.length;}
function toggleAllCustomers(checked){document.querySelectorAll('.customer-check').forEach(el=>el.checked=checked);updateSelectedCount()}
async function bulkAssignCustomers(){const ids=selectedCustomerIds(),userId=Number($('bulk-employee').value),boundAccountId=Number($('bulk-employee-account')?.value||0);if(!ids.length)return showModal('Select customers','Select at least one customer from the current Telegram account.',true);if(!userId)return showModal('Select an employee','Choose the employee who should receive the selected customers.',true);if(!boundAccountId||boundAccountId!==Number($('customer-account-filter').value))return showModal('Select employee account','Choose the Telegram account containing the selected customers. Any eligible employee can receive them.',true);try{const result=await api('/admin/assign/bulk',{method:'POST',body:JSON.stringify({customer_ids:ids,user_id:userId,account_id:Number($('customer-account-filter').value)})});await loadAdminCustomers();showModal('Bulk assignment completed',`${result.count} customer(s) assigned. Existing chat history is preserved.`)}catch(e){showModal('Bulk assignment failed',e.message,true)}}
async function bulkUnassignCustomers(){const ids=selectedCustomerIds();if(!ids.length)return showModal('Select customers','Select at least one customer from the current Telegram account.',true);showModal('Confirm bulk unassignment',`Remove employee assignments from ${ids.length} selected customer(s)? Chat history will be preserved.`,false);$('modal-confirm').onclick=async()=>{try{for(const id of ids)await api('/admin/revoke/'+id,{method:'POST'});await loadAdminCustomers();showModal('Bulk unassignment completed',`${ids.length} customer(s) are now unassigned. Chat history is preserved.`)}catch(e){showModal('Bulk unassignment failed',e.message,true)}}}
async function assignCustomer(id){const selected=$('assign-'+id).value,accountId=Number($('assign-account-'+id)?.value||0),customer=(window.xwalletAdminCustomerRows||[]).find(c=>Number(c.id)===Number(id));if(!selected)return showModal('Select an employee','Choose an active employee from any available department before assigning this customer.',true);if(!accountId||accountId!==Number(customer?.account_id))return showModal('Select employee account','Choose the Telegram account that owns this customer. Any eligible employee can receive the assignment.',true);try{const result=await api('/admin/assign',{method:'POST',body:JSON.stringify({customer_id:id,user_id:Number(selected)})});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('Customer assigned',`Customer #${id} is now assigned to ${result.username} (User ID ${result.public_user_id||result.user_id}). The employee can refresh the Chat Workspace to see the customer.`)}catch(e){showModal('Assignment failed',e.message,true)}}
async function revokeCustomer(id){try{await api('/admin/revoke/'+id,{method:'POST'});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('Assignment removed','The customer is no longer assigned. Chat history has been preserved.')}catch(e){showModal('Operation failed',e.message,true)}}
async function beginTelegram(){
 const phone=$('phone').value.trim();
 if(!phone)return showModal('请填写手机号','请输入包含国家区号的 Telegram 手机号，例如 +1 或 +95。',true);
 $('codehash').value='';$('code').value='';$('tgpassword').value='';
 try{
  const d=await api('/admin/telegram/begin',{method:'POST',body:JSON.stringify({phone})});
  if(!d?.phone_code_hash)throw new Error('Telegram 没有返回 phone_code_hash，验证码会话未建立。');
  $('codehash').value=d.phone_code_hash;
  const route=d.delivery_label||d.telegram_response_type||'未知渠道';
  const trace=d.request_id||'无';
  const destination=d.phone_masked||'号码未返回';
  const nextRoute=d.next_delivery_type?`。后续可用渠道：${d.next_delivery_type}${Number.isFinite(Number(d.next_delivery_timeout))?`，等待 ${d.next_delivery_timeout} 秒`:''}`:'';
  const msg=d.delivery_type==='app'
   ? `本次实际请求号码：${destination}。Telegram 已接受 auth.sendCode 请求，返回 ${d.telegram_response_type}，当前渠道：${route}${nextRoute}。注意：Telegram 不提供验证码消息送达回执，因此接口成功不代表消息已到达。请检查该号码对应的其他已登录 Telegram 会话中的官方服务通知。请勿把验证码提供给任何人。请求编号：${trace}。`
   : `本次实际请求号码：${destination}。Telegram 已接受验证码请求，返回 ${d.telegram_response_type}，指定渠道：${route}${nextRoute}。接口成功不代表消息已送达；请按 Telegram 指定渠道查看验证码。请求编号：${trace}。`;
  showModal(d.delivery_type==='app'?'Telegram 已接受应用内验证码请求':'Telegram 已返回验证码请求',msg,false);
 }catch(e){showModal('Telegram 验证码请求失败',e.message,true)}
}
async function completeTelegram(){try{let d=await api('/admin/telegram/complete',{method:'POST',body:JSON.stringify({phone_code_hash:$('codehash').value.trim(),code:$('code').value.trim(),password:$('tgpassword').value||null})});if(d.needs_password){showModal('需要 Telegram 两步验证','验证码已验证。现在请输入 Telegram 两步验证密码，再次点击「完成授权」。');return;}if($('new-tg-owner')?.value&&d.account_id){await api('/admin/telegram/accounts/'+d.account_id+'/owner',{method:'PUT',body:JSON.stringify({user_id:$('new-tg-owner').value})});}$('new-tg-owner').value='';showModal('Telegram 账号连接成功',`账号：${d.label||''} · ${d.phone_masked||''}。系统已保存加密 Session，正在后台同步会话。`);$('code').value='';$('tgpassword').value='';loadAdmin().catch(err=>console.warn('Admin panel refresh failed:',err))}catch(e){showModal('Telegram 授权失败',e.message,true)}}async function setupUser2FA(id,username){
 try{const setup=await api('/admin/users/'+id+'/2fa/setup',{method:'POST'});
  showModal('Set up 2FA for '+username,'Scan this QR code with the authenticator device that will be used by this account. The account must verify a current 6-digit code before 2FA is enabled.',false,
   `<img class="twofa-qr" src="${setup.qr_data_uri}" alt="2FA QR code"><p>Authenticator label: ${esc(setup.account_label)}</p><p>Manual setup key: <b>${esc(setup.secret)}</b></p><label>6-digit verification code</label><input id="target-2fa-code" inputmode="numeric" autocomplete="one-time-code" placeholder="000000">`);
  $('modal-confirm').textContent='Verify and enable';$('modal-confirm').onclick=async()=>{try{await api('/admin/users/'+id+'/2fa/confirm',{method:'POST',body:JSON.stringify({code:$('target-2fa-code').value.trim()})});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('2FA enabled',username+' must enter an authenticator code at the next login.')}catch(e){showModal('2FA setup failed',e.message,true)}};
 }catch(e){showModal('2FA setup failed',e.message,true)}
}
async function resetUser2FA(id,username){
 showModal('Reset 2FA for '+username,'This clears the current authenticator binding. The user will be able to sign in without a code until a new authenticator is enrolled.',false);
 $('modal-confirm').textContent='Reset 2FA';$('modal-confirm').onclick=async()=>{try{await api('/admin/users/'+id+'/2fa/reset',{method:'POST'});loadAdmin().catch(err=>console.warn('Background admin refresh failed:',err));showModal('2FA reset',username+' can sign in again. Set up a new authenticator when ready.')}catch(e){showModal('2FA reset failed',e.message,true)}};
}
async function open2FASettings(){
 try{
  const status=await api('/me');
  if(status.totp_enabled){
   showModal('2FA 已启用','此账号登录时必须输入 Google Authenticator 的 6 位动态验证码。',false,
    '<label>当前验证码</label><input id="disable-2fa-code" inputmode="numeric" placeholder="输入 6 位验证码"><p class="modal-note">只有在你确认要关闭保护时才使用关闭功能。</p>');
   $('modal-confirm').textContent='关闭 2FA';
   $('modal-confirm').onclick=async()=>{try{await api('/security/2fa/disable',{method:'POST',body:JSON.stringify({code:$('disable-2fa-code').value.trim()})});showModal('2FA 已关闭','下次登录将不再要求动态验证码。')}catch(e){showModal('操作失败',e.message,true)}};
   return;
  }
  const setup=await api('/security/2fa/setup',{method:'POST'});
  showModal('绑定 Google Authenticator','使用 Google Authenticator 扫描二维码。账户名称会显示为 X-Wallet + 当前账号昵称。',false,
   `<img class="twofa-qr" src="${setup.qr_data_uri}" alt="2FA QR code"><p>账户：${esc(setup.account_label)}</p><p>手动密钥：<b>${esc(setup.secret)}</b></p><label>输入 App 中的 6 位验证码完成绑定</label><input id="confirm-2fa-code" inputmode="numeric" placeholder="000000">`);
  $('modal-confirm').textContent='确认绑定';
  $('modal-confirm').onclick=async()=>{try{await api('/security/2fa/confirm',{method:'POST',body:JSON.stringify({code:$('confirm-2fa-code').value.trim()})});showModal('2FA 绑定成功','从下一次登录开始，必须输入 Google Authenticator 的 6 位动态验证码。')}catch(e){showModal('绑定失败',e.message,true)}};
 }catch(e){showModal('2FA 设置失败',e.message,true)}
}
function startPresenceHeartbeat(){if(heartbeatTimer)clearInterval(heartbeatTimer);const beat=()=>{if(token)api('/presence/heartbeat',{method:'POST'}).catch(()=>{})};beat();heartbeatTimer=setInterval(beat,5000)}
let assignmentPollInFlight=false;
async function pollAssignmentNotifications(){
 if(assignmentPollInFlight||!token||!me||['superadmin','admin'].includes(me.role))return;
 assignmentPollInFlight=true;
 try{
  const rows=await api('/notifications');if(!rows.length)return;
  rows.sort((a,b)=>a.id-b.id);showCenterNotice(rows[rows.length-1]);rows.forEach(n=>{notifications.unshift({id:n.id,title:n.title||'New customer assigned',body:n.body,time:n.created_at,customer_id:n.customer_id});});notifications=notifications.slice(0,30);
  $('notify-count').textContent=notifications.length;$('notify-count').classList.remove('hidden');
  $('notification-list').innerHTML=notifications.map(n=>`<div class="notification-row"><b>${esc(n.title)}</b><br>${esc(n.body||n.title)} · ${formatMyanmar(n.time)}</div>`).join('');
  const latest=rows[rows.length-1];if(soundEnabled)speakAssignmentAlert();
   // Assignment notification and inbox refresh are independent server requests.
   // Refresh immediately so staff do not wait for the normal polling interval.
   renderInbox().then(async()=>{if(activeCustomer&&rows.some(n=>Number(n.customer_id)===Number(activeCustomer))){try{await openCustomer(activeCustomer)}catch(err){console.warn('Assigned conversation refresh failed:',err)}}});
  try{await api('/notifications/read',{method:'POST',body:JSON.stringify({ids:rows.map(n=>n.id)})})}catch(e){console.warn('Could not mark notifications read:',e)}
 }catch(e){console.warn('Assignment notification poll failed:',e)}finally{assignmentPollInFlight=false}
}
function playCustomerMessageAlert(){
 try{
  const AudioCtx=window.AudioContext||window.webkitAudioContext;if(!AudioCtx)return;
  const ctx=window.xwalletMessageAudioContext||(window.xwalletMessageAudioContext=new AudioCtx());
  if(ctx.state==='suspended')ctx.resume().catch(()=>{});
  const beep=(start)=>{const osc=ctx.createOscillator(),gain=ctx.createGain();osc.type='sine';osc.frequency.value=880;gain.gain.setValueAtTime(0.0001,ctx.currentTime+start);gain.gain.exponentialRampToValueAtTime(0.16,ctx.currentTime+start+0.012);gain.gain.exponentialRampToValueAtTime(0.0001,ctx.currentTime+start+0.13);osc.connect(gain);gain.connect(ctx.destination);osc.start(ctx.currentTime+start);osc.stop(ctx.currentTime+start+0.14)};
  beep(0);beep(0.22);
 }catch(e){console.warn('Customer message sound unavailable:',e.message)}
}
function speakAssignmentAlert(){
 try{
  if(!window.speechSynthesis||!window.SpeechSynthesisUtterance)return;
  const synth=window.speechSynthesis;const utter=new SpeechSynthesisUtterance('You have a new customer assignment. Please check your chat workspace.');utter.lang='en-US';utter.rate=.96;utter.pitch=1.08;
  let spoken=false;const choose=()=>{if(spoken)return;spoken=true;const voices=synth.getVoices()||[];const female=voices.find(v=>/samantha|victoria|zira|aria|jenny|ava|susan|female|siri.*female/i.test(v.name))||voices.find(v=>/^en[-_]US/i.test(v.lang));if(female)utter.voice=female;synth.speak(utter)};
  synth.cancel();if(synth.getVoices().length)choose();else{synth.onvoiceschanged=()=>{synth.onvoiceschanged=null;choose()};setTimeout(()=>{if(synth.getVoices().length)choose()},800)}
 }catch(e){console.warn('Speech alert unavailable:',e)}
}

function pushNotification(customer){const note={id:customer.id,title:customer.alias||('Customer #'+customer.id),time:new Date().toISOString()};notifications.unshift(note);notifications=notifications.slice(0,30);$('notify-count').textContent=notifications.length;$('notify-count').classList.remove('hidden');$('notification-list').innerHTML=notifications.map(n=>`<div class="notification-row"><b>New customer assigned</b><br>${esc(n.title)} · ${formatMyanmar(n.time)}</div>`).join('');if(soundEnabled){try{const synth=window.speechSynthesis;if(synth){const utter=new SpeechSynthesisUtterance('You have a new user, please check.');utter.lang='en-US';const voices=synth.getVoices();const female=voices.find(v=>/female|samantha|victoria|zira|aria|jenny/i.test(v.name));if(female)utter.voice=female;utter.rate=1;synth.cancel();synth.speak(utter)}}catch(e){console.warn('notification speech unavailable',e)}}}
function toggleNotifications(){$('notification-pop').classList.toggle('hidden')}
function clearNotifications(){notifications=[];$('notify-count').classList.add('hidden');$('notification-list').textContent='No new notifications.'}
function toggleSound(){soundEnabled=!soundEnabled;localStorage.setItem('xwallet_sound',soundEnabled?'on':'off');$('sound-toggle').title=soundEnabled?'Sound on':'Sound off';$('sound-toggle').setAttribute('aria-label',$('sound-toggle').title);$('sound-toggle').style.opacity=soundEnabled?'1':'.5';if(soundEnabled&&window.speechSynthesis){const u=new SpeechSynthesisUtterance('Notifications enabled');u.lang='en-US';window.speechSynthesis.speak(u)}}
function toggleTheme(){const light=document.body.classList.toggle('light-theme');localStorage.setItem('xwallet_theme',light?'light':'dark');$('theme-toggle').textContent=light?'☾ Dark':'☀︎ Light'}
const translations={'聊天工作台':'Chat Workspace','管理后台':'Admin Dashboard','管理后台':'Admin Dashboard','社交平台快捷入口':'Social Channels','退出登录':'Log out','搜索客户编号 / 昵称':'Search customer ID / nickname','全部':'All','未读':'Unread','未回':'Unreplied','选择一个客户':'Select a customer','输入消息...':'Type a message...','创建员工 / 管理员':'Create Employee / Admin','创建团队':'Create Team','连接 Telegram 个人账号':'Connect Telegram Account','账号与统计':'Accounts & Statistics','刷新管理数据':'Refresh Admin Data','员工账号':'Employee Accounts','团队管理':'Team Management','Telegram 客户（管理员可见真实资料）':'Telegram Customers (Admin View)','Telegram 连接账号':'Connected Telegram Accounts','确定':'Confirm','关闭':'Close','登录':'Log in','创建账号':'Create Account','创建团队':'Create Team','完成授权':'Complete Authorization','发送验证码':'Send Code','刷新管理数据':'Refresh Admin Data','选择 Telegram 账号':'Select Telegram Account','快速选择 Telegram 账号':'Quick Select Telegram Account','服务概览 · 今日数据':'Service Overview · Today','今日接待成员数':'Members Received Today','处理中会话数':'Active Conversations','在线成员数':'Online Employees','今日打卡次数':'Attendance Check-ins Today','员工打卡记录 · 今日':'Employee Attendance · Today','按员工查看打卡成员':'View Attendance by Employee','刷新员工打卡次数':'Refresh Employee Attendance','开始时间':'Start Time','离线时间':'Break Duration','回座时间':'Return Time','Eat / Smoking / Pee / Tolied / Other':'Eat / Smoking / Pee / Tolied / Other','按员工查看在线成员':'Filter by Employee','刷新员工状态':'Refresh Employee Status','在线':'Online','离线':'Offline','选择 Telegram 账号':'Select Telegram Account','暂无已分配客户':'No assigned customers','请输入消息...':'Type a message...','未读':'Unread','未回':'Unreplied','社交平台快捷入口':'Social Channels','超级管理员 / 管理后台':'Super Admin / Dashboard','连接 Telegram 个人账号':'Connect Telegram Account','员工账号':'Employee Accounts','团队管理':'Team Management','账号与统计':'Accounts & Statistics','Telegram 连接账号':'Connected Telegram Accounts','Telegram 客户（管理员可见真实资料）':'Telegram Customers (Admin View)','不加入团队':'No Team','选择一个客户':'Select a customer','客户昵称':'Customer nickname','保存客户资料':'Save Customer Profile','设置当前账号 2FA':'Set Up Current Account 2FA','公司客服系统 · 独立员工登录':'Company Support System · Separate Employee Login','用户名':'Username','密码':'Password','Google Authenticator 验证码':'Google Authenticator Code','验证并登录':'Verify & Log In','💬 聊天工作台':'💬 Chat Workspace','⚙ 管理后台':'⚙ Admin Dashboard','🔗 社交平台快捷入口':'🔗 Social Channels','退出登录':'Log Out','聊天工作台':'Chat Workspace','工作时区：Asia/Yangon':'Work Time Zone: Asia/Yangon','今日接待成员数':'Members Received Today','今日接待成员':'Members Received Today','今日成员消息数':'Customer Messages Today','今日发送消息':'Messages Sent Today','添加时间':'Created At','创建管理员 / 最近操作':'Created By / Last Admin Action','正在读取员工数据…':'Loading employee data…','创建员工 / 管理员':'Create Employee / Administrator','创建账号':'Create Account','连接 Telegram 个人账号':'Connect Telegram Account','发送验证码':'Send Verification Code','完成授权':'Complete Authorization','验证码只在后端登录流程中使用；Session 加密保存。':'Verification codes are used only in the server-side login flow; sessions are encrypted.','超级管理员、管理员和员工均可绑定 Google Authenticator。':'Super admins, administrators, and employees can enroll Google Authenticator.','设置当前账号 2FA':'Set Up 2FA for Current Account','Saved Messages':'Saved Messages','Archived':'Archived','Admin private':'Admin private','暂无团队':'No teams yet','Telegram 客户（管理员可见真实资料）':'Telegram Customers (Admin Can View Full Profiles)','选择 Telegram 账号':'Select Telegram Account','所有平台只尝试在当前工作台内嵌显示，不调用 Windows 桌面应用、不跳转新标签页，也不启动外部程序。':'Platforms are only attempted inside this workspace. No Windows desktop app, new tab, or external program is launched.','请选择平台。为避免员工离开 CRM，本页面不会打开桌面软件或外部标签页。若平台自身禁止 iframe 嵌入，页面会无法加载；这是平台的安全策略，CRM 无法绕过。':'Choose a platform. This workspace will not launch desktop software or open external tabs. If a platform blocks iframe embedding, it may not load; this is the platform’s security policy.','提示':'Notice','关闭':'Close','确定':'Confirm','暂无已分配客户':'No assigned customers','转发到':'Forward to','请先选择一个 Telegram 连接账号。':'Please select a connected Telegram account first.','此 Telegram 账号目前没有客户。':'There are no customers on this Telegram account.','新密码':'New Password','团队':'Team','当前验证码':'Current Verification Code','只有在你确认要关闭保护时才使用关闭功能。':'Only disable this protection if you are sure.','输入 App 中的 6 位验证码完成绑定':'Enter the current 6-digit code from the authenticator app to finish enrollment'};
function toggleLanguage(){uiLanguage=uiLanguage==='zh'?'en':'zh';localStorage.setItem('xwallet_language',uiLanguage);document.querySelectorAll('h1,h2,h3,button,label,p,option').forEach(el=>{if(el.querySelector('svg'))return;if(!el.dataset.originalText)el.dataset.originalText=el.textContent;const original=el.dataset.originalText.trim();if(uiLanguage==='en'&&translations[original])el.textContent=translations[original];else if(uiLanguage==='zh')el.textContent=el.dataset.originalText});document.querySelectorAll('input[placeholder],textarea[placeholder]').forEach(el=>{if(!el.dataset.originalPlaceholder)el.dataset.originalPlaceholder=el.placeholder;const v=el.dataset.originalPlaceholder;if(uiLanguage==='en'&&translations[v])el.placeholder=translations[v];else if(uiLanguage==='zh')el.placeholder=el.dataset.originalPlaceholder});$('language-toggle').textContent=uiLanguage==='zh'?'中文 / English':'English / 中文'}
const channelUrls={
 whatsapp:{name:'WhatsApp',logo:'/static/logos/whatsapp.svg',api:'WhatsApp Business Platform / Cloud API'},
 instagram:{name:'Instagram',logo:'/static/logos/instagram.svg',api:'Instagram Graph API'},
 tiktok:{name:'TikTok',logo:'/static/logos/tiktok.svg',api:'TikTok Business / approved messaging API'},
 line:{name:'LINE',logo:'/static/logos/line.svg',api:'LINE Messaging API'}
};
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}

function roleLabel(role){return ({superadmin:'Super Admin',admin:'Administrator',chatting:'Chatting',finding:'Finding',online_service:'Online Service',employee:'Chatting'})[role]||role}
function formatMyanmar(value){if(!value)return '--';const d=new Date(value);if(Number.isNaN(d.getTime()))return String(value);return new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Yangon',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(d)+' (MMT)'}
$('compose').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send()}});$('password').addEventListener('keydown',e=>{if(e.key==='Enter')login()});$('login-2fa-code').addEventListener('keydown',e=>{if(e.key==='Enter')verifyLogin2FA()});window.addEventListener('focus',()=>{if(token&&$('inbox')&&!$('inbox').classList.contains('hidden'))renderInbox()});

if(localStorage.getItem('xwallet_theme')==='light'){document.body.classList.add('light-theme');$('theme-toggle').textContent='☾ Dark'}if(uiLanguage==='en')toggleLanguage();if($('sound-toggle')){$('sound-toggle').title=soundEnabled?'Sound on':'Sound off';$('sound-toggle').style.opacity=soundEnabled?'1':'.5'}
if(employeeRoute){$('password').focus()}
if(token)init();

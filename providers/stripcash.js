// Stripcash Models Database API adapter.
// Endpoint URL and JSON schema must come from your authenticated Stripcash partner docs.
// Do not replace this with a guessed/public website endpoint.
const ALLOWED_FIELDS = new Set([
  'id','username','nickname','displayName','country','countryCode','gender',
  'tags','viewers','viewersCount','thumbnail','thumbnailUrl','thumbnail_url','image_url','imageUrl','image_url_640x480','image_url_360x270','preview','previewUrl','preview_url','snapshot','snapshotUrl','snapshot_url','avatar','isOnline','embedUrl','embed_url','iframe_embed','iframeEmbed','playerUrl','player_url',
  'status','profileUrl','profile_url','roomUrl','room_url','privacy','isPrivate','private','isHidden','hidden',
  'age','display_age','city','about','description','bio','interests','workingHours','working_hours','photos','photo_urls','videos','video_urls','isVerified','verified','hd','isNew','is_new',
  'isAvailable','stream','CDNConfig','privateChatAvailable','private_chat_available','canPrivateChat','can_private_chat','privateChatEnabled','private_chat_enabled','isPrivateChatAvailable','is_private_chat_available','privateChatUrl','private_chat_url','chatUrl','chat_url'
]);

function getPath(obj, path) {
  if (!path) return obj;
  return path.split('.').reduce((v, k) => v == null ? undefined : v[k], obj);
}
function findModels(payload, path) {
  const explicit = getPath(payload, path);
  if (Array.isArray(explicit)) return explicit;
  if (Array.isArray(payload)) return payload;
  for (const candidate of [payload?.models,payload?.data?.models,payload?.data?.items,payload?.items,payload?.results,payload?.data?.results,payload?.data]) if (Array.isArray(candidate)) return candidate;
  return null;
}
function getFirst(obj, keys) {
  for (const key of keys) {
    const v = obj?.[key];
    if (v !== undefined && v !== null && v !== '') return v;
  }
  return null;
}
function safeImageUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  try { const raw=value.trim().replace(/^\/\//,'https://').replace(/^http:\/\//i,'https://'); const u=new URL(raw); return u.protocol==='https:' ? u.toString() : null; } catch { return null; }
}
function safeProviderUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return null;
  try {
    const u = new URL(value.trim());
    if (u.protocol !== 'https:' || !['stripchat.com','www.stripchat.com','stripcash.com','www.stripcash.com','api.stripcash.com','creative.whitetrafsa.com'].includes(u.hostname)) return null;
    return u.toString();
  } catch { return null; }
}
// Fail closed for common explicit privacy flags. The exact Stripcash privacy
// schema must be reviewed from the partner API response before production.
function passesBasicPrivacyCheck(model) {
  if (!model || typeof model !== 'object') return false;
  if (model.isPrivate === true || model.private === true ||
      model.isHidden === true || model.hidden === true) return false;
  if (model.isAvailable === false) return false;
  const p = model.privacy;
  if (p && typeof p === 'object') {
    if (p.isPrivate === true || p.private === true ||
        p.isHidden === true || p.hidden === true ||
        p.public === false || p.isPublic === false) return false;
  }
  return true;
}
function normalizeModel(m) {
  // Return only fields useful for a public listing; never expose bearer tokens
  // or raw private account metadata to browser clients.
  const out = {
    provider: 'stripcash',
    id: getFirst(m, ['id','modelId','userId','username']),
    username: getFirst(m, ['username','nickname','displayName','name']),
    displayName: getFirst(m, ['displayName','display_name','nickname','name','username']),
    age: Number.isFinite(Number(getFirst(m, ['age','display_age']))) && Number(getFirst(m, ['age','display_age'])) >= 18 ? Number(getFirst(m, ['age','display_age'])) : null,
    country: getFirst(m, ['country','countryName','countryCode']),
    city: getFirst(m, ['city','hometown']),
    gender: getFirst(m, ['gender']),
    tags: getFirst(m, ['tags','tagList']) || [],
    interests: getFirst(m, ['interests','tags','tagList']) || [],
    about: getFirst(m, ['about','description','bio']),
    workingHours: getFirst(m, ['workingHours','working_hours','schedule']),
    photos: (Array.isArray(getFirst(m, ['photos','photo_urls'])) ? getFirst(m, ['photos','photo_urls']) : []).map(safeImageUrl).filter(Boolean).slice(0,20),
    videos: (Array.isArray(getFirst(m, ['videos','video_urls'])) ? getFirst(m, ['videos','video_urls']) : []).map(safeImageUrl).filter(Boolean).slice(0,10),
    isVerified: getFirst(m, ['isVerified','verified']) === true,
    hd: getFirst(m, ['hd','broadcastHD']) === true,
    isNew: getFirst(m, ['isNew','is_new']) === true,
    viewers: getFirst(m, ['viewers','viewersCount','viewerCount']),
    thumbnail: safeImageUrl(getFirst(m, ['image_url_640x480','image_url_360x270','thumbnail','thumbnailUrl','thumbnail_url','preview','previewUrl','preview_url','snapshot','snapshotUrl','snapshot_url','image','imageUrl','image_url','avatar','avatarUrl','avatar_url'])),
    embedChatUrl: safeProviderUrl(getFirst(m, ['embedUrl','embed_url','iframe_embed','iframeEmbed','playerUrl','player_url'])),
    isOnline: getFirst(m, ['isOnline','online','status']) ?? true,
    profileUrl: safeProviderUrl(getFirst(m, ['profileUrl','profile_url','url'])),
    roomUrl: safeProviderUrl(getFirst(m, ['roomUrl','room_url','chatUrl','chat_url','profileUrl','profile_url','url'])),
    privateChatAvailable: getFirst(m, ['privateChatAvailable','private_chat_available','canPrivateChat','can_private_chat','privateChatEnabled','private_chat_enabled','isPrivateChatAvailable','is_private_chat_available']),
    privateChatUrl: safeProviderUrl(getFirst(m, ['privateChatUrl','private_chat_url'])),
    // Playback is intentionally not synthesized from undocumented stream data.
    playerMode: getFirst(m, ['embedUrl','embed_url','iframe_embed','iframeEmbed','playerUrl','player_url']) ? 'authorized-embed-candidate' : 'authorized-player-required'
  };
  for (const k of Object.keys(out)) if (out[k] === null) delete out[k];
  return out;
}

async function fetchStripcashModels(config = {}) {
  const url = String(config.url || process.env.STRIPCASH_MODELS_URL || '').trim();
  const token = config.token || process.env.STRIPCASH_BEARER_TOKEN || '';
  if (!url) { const e = new Error('Missing authorized Stripchat / Stripcash API URL'); e.status = 503; throw e; }
  let parsed;
  try { parsed = new URL(url); } catch { throw new Error('Provider API URL is invalid.'); }
  if (parsed.protocol !== 'https:' || !['stripchat.com','www.stripchat.com','stripcash.com','www.stripcash.com','api.stripcash.com','go.whitetrafsa.com'].includes(parsed.hostname)) throw new Error('Provider API must use an approved HTTPS Stripchat / Stripcash host.');
  // The official Aggregators API identifies the API owner with the userId query parameter.
  if (parsed.hostname === 'go.whitetrafsa.com' && config.userId && /\/api\/models(?:\/online)?$/.test(parsed.pathname)) {
    parsed.searchParams.set('userId', String(config.userId));
  }
  const headers = { 'Accept': 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(parsed.toString(), { method: 'GET', headers, signal: AbortSignal.timeout(20000) });
  if (!response.ok) {
    const body = (await response.text()).slice(0, 300);
    const e = new Error(`Provider API returned HTTP ${response.status}: ${body}`); e.status = 502; throw e;
  }
  const payload = await response.json();
  const path = config.arrayPath || process.env.STRIPCASH_MODELS_ARRAY_PATH || 'models';
  const models = findModels(payload, path);
  if (!models) throw new Error(`Could not find a models array at "${path}". Check the provider's actual JSON response.`);
  const visible = models.filter(passesBasicPrivacyCheck).map(normalizeModel).filter(m => m.username || m.id);
  return { provider:'stripcash', status:'connected', count:visible.length, rawCount:models.length, models:visible.slice(0,50), fetchedAt:new Date().toISOString() };
}
module.exports = { fetchStripcashModels };

/* Browser API requests and validation. Catalogue is shared with the Python relay. */
(() => {
  let catalog;
  const fail = (message) => { throw new Error(message); };
  const vendor = (id) => catalog.providers.find((item) => item.id === id);
  const identify = (profile) => {
    if (profile.vendor_id && vendor(profile.vendor_id)) return profile.vendor_id;
    try {
      const host = new URL(profile.endpoint).hostname;
      return catalog.providers.find((item) => item.hosts.includes(host))?.id || 'custom';
    } catch { return 'custom'; }
  };
  const capability = (profile) => vendor(identify(profile))?.models.find((item) => item.id === profile.model)
    || (profile.vision_supported === true ? { vision: true, role: '自定义（用户确认视觉能力）' } : undefined);
  const normalizeStrength = (value) => ({ medium: 'standard', auto: 'standard', max: 'high' }[value] || value || 'standard');
  const strengthParams = (profile, strength = profile.strength) => {
    const cap = capability(profile);
    const level = normalizeStrength(strength);
    if (!['low', 'standard', 'high'].includes(level)) fail('当前模型不支持所选推理强度。');
    if (!cap?.effort) {
      if (strength && !['auto', 'standard', 'medium'].includes(strength)) fail('当前模型不支持所选推理强度。');
      return {};
    }
    return structuredClone(cap.effort[level]);
  };
  const validate = (profile, { allowLegacy = false } = {}) => {
    const spec = vendor(profile.vendor_id || identify(profile));
    if (!spec) fail('请选择 AI 厂商。');
    let url;
    try { url = new URL(profile.endpoint); } catch { fail('API 地址格式错误。'); }
    const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
    if (!url.hostname || (url.protocol !== 'https:' && !(local && url.protocol === 'http:'))
      || url.username || url.password || url.search || url.hash) fail('API 地址需为 HTTPS（本机可用 HTTP），不能包含账号、查询参数或片段。');
    if (/\/(chat\/completions|messages|responses)\/?$/.test(url.pathname)) fail('请填写 Base URL，不要附加 chat/completions、messages 或 responses。');
    if (!profile.model || profile.model !== profile.model.trim() || /[\s\x00-\x1f\x7f]/.test(profile.model)) fail('模型 ID 无效，请重新选择。');
    if (!allowLegacy && spec.id !== 'custom' && !spec.models.some((item) => item.id === profile.model)) fail('当前厂商不支持所选模型；请从目录选择，其他模型请使用自定义接口并测试。');
    if (!profile.api_key) fail('API Key 不能为空。');
    if (/[^\x21-\x7e]/.test(profile.api_key)) fail('API Key 含空格、换行或非法字符，请重新粘贴原始密钥。');
    strengthParams(profile);
    return profile;
  };
  const errorMessage = (status, payload = {}) => {
    // Never echo provider error bodies: some providers include credentials in errors.
    const code = String(payload.error?.code || payload.error?.type || '').toLowerCase();
    const hint = String(payload.error?.message || payload.message || '').toLowerCase();
    if (status === 401 || /invalid_api_key|authentication/.test(code)) return 'API Key 验证失败，请检查密钥是否正确。';
    if (status === 403) return '没有访问此模型的权限，请检查账号授权、地区和 API Key 权限。';
    if (status === 404 || /model_not_found|invalid_model|modelnotexist/.test(code)
      || /model.{0,50}(not found|not exist|invalid|unsupported)|supported api model names/.test(hint)) return '模型 ID 无效或端点不存在，请检查所选模型与 Base URL。';
    if (status === 429) return 'API 请求频率或额度受到限制，请检查额度或稍后重试。';
    if (status === 400 || status === 422) return 'API 参数不被接受，请检查模型 ID、接口协议及强度支持情况。';
    return `API 服务异常（HTTP ${status}），请稍后重试。`;
  };
  const connectionError = (error) => error.name === 'TimeoutError' || error.name === 'AbortError'
    ? 'API 服务连接超时，请检查网络。'
    : '浏览器无法连接 API，请检查网络、地址和厂商的跨源访问（CORS）设置；尚未验证成功。';
  const anthropic = (profile) => profile.provider === 'anthropic' || profile.vendor === 'Claude';
  const address = (profile) => {
    const base = profile.endpoint.replace(/\/+$/, '');
    return anthropic(profile) ? `${base.endsWith('/v1') ? base : `${base}/v1`}/messages` : `${base}/chat/completions`;
  };
  const headers = (profile) => anthropic(profile)
    ? { 'Content-Type': 'application/json', 'x-api-key': profile.api_key, 'anthropic-version': '2023-06-01', 'anthropic-dangerous-direct-browser-access': 'true' }
    : { 'Content-Type': 'application/json', ...(profile.mode === 'local' ? {} : { Authorization: `Bearer ${profile.api_key}` }) };
  const probe = async (profile, options) => {
    validate(profile, options);
    const cap = capability(profile);
    let body = { model: profile.model, messages: [{ role: 'user', content: 'Reply OK.' }], stream: false, ...strengthParams(profile) };
    if (anthropic(profile)) {
      // Adaptive thinking requires a larger cap than the compatible protocol probe.
      body.thinking = { type: 'adaptive' };
      body.max_tokens = 1024;
    } else {
      // Limit total generated tokens, including reasoning, while testing the actual selected effort.
      body[identify(profile) === 'openai' && cap?.effort ? 'max_completion_tokens' : 'max_tokens'] = 64;
    }
    let response;
    try { response = await fetch(address(profile), { method: 'POST', headers: headers(profile), body: JSON.stringify(body), redirect: 'error', signal: AbortSignal.timeout(20000) }); }
    catch (error) { fail(connectionError(error)); }
    let payload; try { payload = await response.json(); }
    catch (error) { fail(error.name === 'TimeoutError' || error.name === 'AbortError' ? connectionError(error) : 'API 返回的不是有效 JSON，端点或协议可能不匹配。'); }
    if (!response.ok) fail(errorMessage(response.status, payload));
    const valid = anthropic(profile) ? payload.type === 'message' && Array.isArray(payload.content) : Boolean(payload.choices?.[0]?.message);
    if (!valid) fail('API 返回格式与当前厂商协议不匹配，尚未验证成功。');
    return { verified_at: new Date().toISOString(), catalog_version: catalog.updated_at };
  };
  window.YuganModels = { init(value) { catalog = value; }, get catalog() { return catalog; }, vendor, identify, capability, normalizeStrength, strengthParams, validate, errorMessage, connectionError, anthropic, address, headers, probe };
})();

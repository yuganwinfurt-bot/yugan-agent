/* Keeps drafts separate from the active browser profile until a real probe succeeds. */
(() => {
  window.YuganModelForm = (options) => {
    const $ = (id) => document.getElementById(id);
    const models = window.YuganModels;
    const levels = ['low', 'standard', 'high'];
    const labels = ['低', '标准', '高'];
    const strengthSlider = window.YuganMagneticStrength($('model-strength'));
    let editing = null, busy = false, revision = 0, previousVendor = 'deepseek', advancedSnapshot = null;
    const status = (message, error = false) => {
      $('model-settings-status').textContent = message;
      $('model-settings-status').classList.toggle('model-error', error);
    };
    models.catalog.providers.forEach((spec) => $('model-vendor').add(new Option(spec.name, spec.id)));
    const refreshStrength = () => {
      const profile = { vendor_id: $('model-vendor').value, model: $('model-id').value,
        vision_supported: $('model-vendor').value === 'custom' && $('model-custom-vision').checked };
      const cap = models.capability(profile);
      $('model-strength').disabled = !cap?.effort;
      if (!cap?.effort && !$('view-model-advanced').classList.contains('active')) $('model-strength').value = '1';
      strengthSlider.sync();
      const level = Number($('model-strength').value);
      $('model-strength-value').textContent = labels[level];
      $('model-strength-help').textContent = !cap?.effort
        ? '当前模型不支持强度调节（或尚未核对该能力），使用模型默认设置。'
        : ['速度优先，适合简单任务。', '速度和能力平衡，适合日常任务。', '使用厂商支持的较高推理强度，可能更慢、消耗更多。'][level];
      $('model-capabilities').textContent = cap
        ? `${cap.role} · ${cap.vision ? '支持视觉输入' : '仅文本输入'} · ${cap.effort ? '支持强度调节' : '不支持三级强度调节'}`
        : '自定义模型能力未核对；不会猜测视觉或强度支持情况。';
      const spec = models.vendor($('model-vendor').value);
      $('model-custom-vision-field').hidden = spec.id !== 'custom';
      const custom = spec.id === 'custom' || $('model-endpoint').value.replace(/\/+$/, '') !== spec.endpoint || $('model-id').value !== $('model-choice').value || !spec.models.some((item) => item.id === $('model-id').value);
      $('model-custom-state').hidden = !custom;
      $('model-custom-summary').hidden = !custom;
      $('model-custom-summary').textContent = spec.id === 'custom' && $('model-id').value
        ? `自定义 · ${$('model-id').value}` : '自定义配置';
      $('model-advanced-vendor').textContent = spec.name;
      $('restore-model-defaults').disabled = spec.id === 'custom';
    };
    const choices = (id) => {
      const spec = models.vendor(id);
      $('model-choice').replaceChildren(new Option('请选择模型', ''));
      spec.models.forEach((item) => $('model-choice').add(new Option(`${item.name} · ${item.id}`, item.id)));
      if (id === 'custom') $('model-choice').add(new Option('手动填写模型 ID（高级设置）', '__custom__'));
      $('model-choice').value = spec.models[0]?.id || '__custom__';
    };
    const reset = () => {
      editing = null; $('model-form').reset(); previousVendor = 'deepseek';
      $('model-vendor').value = 'deepseek'; choices('deepseek');
      $('model-endpoint').value = models.vendor('deepseek').endpoint;
      $('model-id').value = $('model-choice').value;
      $('model-key').type = 'password'; $('reveal-model-key').textContent = '显示';
      $('model-key').placeholder = '粘贴你的 API Key'; $('model-key').required = true;
      $('model-key-confirmation').hidden = true; advancedSnapshot = null;
      $('model-advanced-status').textContent = '';
      refreshStrength(); revision += 1;
    };
    const edit = (profile) => {
      reset(); editing = profile;
      const id = models.identify(profile);
      previousVendor = id; $('model-vendor').value = id; choices(id);
      $('model-name').value = profile.name;
      $('model-endpoint').value = profile.endpoint; $('model-id').value = profile.model;
      $('model-custom-vision').checked = profile.vision_supported === true;
      if (![...$('model-choice').options].some((item) => item.value === profile.model)) {
        $('model-choice').add(new Option(`已保存：${profile.model}（旧配置，测试后保留）`, profile.model));
      }
      $('model-choice').value = profile.model;
      $('model-strength').value = String(Math.max(0, levels.indexOf(models.normalizeStrength(profile.strength))));
      $('model-key').required = false; $('model-key').placeholder = '留空则保留已保存的 Key';
      refreshStrength();
      status(`正在编辑：${profile.name}；验证失败会保留原有配置。`);
    };
    $('model-vendor').addEventListener('change', () => {
      const id = $('model-vendor').value;
      const old = models.vendor(previousVendor);
      const overridden = $('model-endpoint').value.replace(/\/+$/, '') !== old.endpoint || !old.models.some((item) => item.id === $('model-id').value);
      const keep = overridden && !window.confirm('当前有自定义配置。确定：恢复新厂商默认值；取消：保留手动值，保存前仍会校验厂商与模型。');
      choices(id);
      if (!keep) { $('model-endpoint').value = models.vendor(id).endpoint; $('model-id').value = id === 'custom' ? '' : $('model-choice').value; }
      if ($('model-key').value || editing?.api_key) {
        $('model-key-confirmation').hidden = false; $('confirm-model-key').checked = false;
      }
      previousVendor = id; $('model-strength').value = '1'; refreshStrength();
      status('已切换厂商；请确认 API Key 属于新厂商，原有启用配置尚未改变。');
    });
    $('model-choice').addEventListener('change', () => {
      $('model-id').value = $('model-choice').value === '__custom__' ? '' : $('model-choice').value;
      $('model-strength').value = '1'; refreshStrength();
    });
    $('model-key').addEventListener('input', () => {
      // Explicitly typing/pasting a replacement acknowledges its provider; browser fill still must probe.
      if ($('model-key').value) $('confirm-model-key').checked = true;
    });
    ['model-id', 'model-endpoint', 'model-strength', 'model-custom-vision'].forEach((id) => $(id).addEventListener('input', refreshStrength));
    ['model-form', 'model-advanced'].forEach((id) => {
      $(id).addEventListener('input', () => {
        revision += 1; status('配置已更改，需测试通过后才能启用。');
        if (id === 'model-advanced') $('model-advanced-status').textContent = '';
      });
      $(id).addEventListener('change', () => { revision += 1; });
    });
    const advancedValues = () => ({ endpoint: $('model-endpoint').value,
      model: $('model-id').value, vision: $('model-custom-vision').checked,
      strength: $('model-strength').value });
    const prepareAdvanced = () => {
      advancedSnapshot = advancedValues();
      $('model-advanced-status').textContent = '';
      $('model-advanced-status').classList.remove('model-error');
      refreshStrength();
    };
    const syncModelChoice = () => {
      const id = $('model-id').value;
      if ([...$('model-choice').options].some((item) => item.value === id)) $('model-choice').value = id;
      refreshStrength();
    };
    const leaveAdvanced = () => {
      syncModelChoice(); options.navigate('settings', editing?.id); refreshStrength();
    };
    const saveAdvanced = () => {
      try {
        const spec = models.vendor($('model-vendor').value);
        // Reuse the same URL/model checks, without requiring a Key or making an API request.
        models.validate({ vendor_id: spec.id, endpoint: $('model-endpoint').value.replace(/\/+$/, ''),
          model: $('model-id').value, api_key: 'format-check-only', strength: 'standard' },
        { allowLegacy: editing?.model === $('model-id').value && models.identify(editing) === spec.id });
        revision += 1; leaveAdvanced();
        status('高级设置已保存到当前草稿；测试通过后才能启用。');
      } catch (error) {
        $('model-advanced-status').textContent = error.message;
        $('model-advanced-status').classList.add('model-error');
      }
    };
    $('open-model-advanced').addEventListener('click', () => options.navigate('model-advanced', editing?.id));
    $('back-model-settings').addEventListener('click', leaveAdvanced);
    $('save-model-advanced').addEventListener('click', saveAdvanced);
    $('cancel-model-advanced').addEventListener('click', () => {
      if (advancedSnapshot) {
        $('model-endpoint').value = advancedSnapshot.endpoint;
        $('model-id').value = advancedSnapshot.model;
        $('model-custom-vision').checked = advancedSnapshot.vision;
        $('model-strength').value = advancedSnapshot.strength;
        revision += 1;
      }
      leaveAdvanced();
    });
    $('restore-model-defaults').addEventListener('click', () => {
      const spec = models.vendor($('model-vendor').value);
      if (!spec.endpoint) return;
      $('model-endpoint').value = spec.endpoint;
      $('model-id').value = spec.models.some((item) => item.id === $('model-choice').value)
        ? $('model-choice').value : spec.models[0].id;
      $('model-custom-vision').checked = false;
      revision += 1; refreshStrength();
      $('model-advanced-status').classList.remove('model-error');
      $('model-advanced-status').textContent = '已恢复厂商默认配置；尚未启用。';
    });
    $('reveal-model-key').addEventListener('click', () => {
      const reveal = $('model-key').type === 'password'; $('model-key').type = reveal ? 'text' : 'password';
      $('reveal-model-key').textContent = reveal ? '隐藏' : '显示';
      $('reveal-model-key').setAttribute('aria-pressed', String(reveal));
    });
    const read = () => {
      const spec = models.vendor($('model-vendor').value);
      if (!spec) throw new Error('请选择 AI 厂商。');
      if (!$('model-choice').value) throw new Error('请选择有效模型。');
      if (!$('model-key-confirmation').hidden && !$('confirm-model-key').checked) throw new Error('厂商已更改，请确认现有 Key 属于此厂商，或重新填写 Key。');
      const profile = {
        ...(editing || {}), id: editing?.id || '',
        vendor_id: spec.id, vendor: spec.vendor, provider: spec.provider, mode: 'api',
        name: $('model-name').value.trim() || `${spec.vendor} · ${$('model-id').value}`,
        endpoint: $('model-endpoint').value.replace(/\/+$/, ''), model: $('model-id').value,
        api_key: $('model-key').value || editing?.api_key || '',
        strength: levels[Number($('model-strength').value)],
        vision_supported: spec.id === 'custom' && $('model-custom-vision').checked,
      };
      models.validate(profile, { allowLegacy: editing?.model === profile.model && models.identify(editing) === profile.vendor_id });
      const cap = models.capability(profile);
      profile.effort_supported = Boolean(cap?.effort); profile.vision_supported = cap?.vision === true;
      profile.custom_configuration = spec.id === 'custom' || profile.endpoint !== spec.endpoint || profile.model !== $('model-choice').value;
      // Preserve the legacy relay schema for an unchanged, catalogue-external saved model.
      if (editing && !editing.vendor_id && editing.model === profile.model && !spec.models.some((item) => item.id === profile.model)) profile.vendor_id = '';
      return profile;
    };
    const run = async (save) => {
      if (busy) return;
      busy = true; $('save-model').disabled = true; $('test-model').disabled = true;
      try {
        if (options.isBusy()) throw new Error('Agent 任务正在运行，请结束后再测试或保存模型。');
        const profile = read(); const snapshot = revision;
        status('正在实际测试 API（最多 20 秒），原有模型继续使用…');
        const result = await models.probe(profile, { allowLegacy: editing?.model === profile.model && models.identify(editing) === models.identify(profile) });
        if (snapshot !== revision || JSON.stringify(profile) !== JSON.stringify(read())) throw new Error('测试期间配置已更改，请重新测试当前输入。');
        if (save) {
          profile.id ||= crypto.randomUUID().replaceAll('-', '');
          await options.save({ ...profile, ...result });
          options.finished(); reset();
          status(`已验证、保存并启用：${profile.vendor} · ${profile.model}。`);
        } else status('测试通过：密钥、模型与请求协议已被 API 接受；尚未保存或启用。');
      } catch (error) { status(`配置验证失败，原有模型配置已保留。${error.message}`, true); }
      finally { busy = false; $('save-model').disabled = false; $('test-model').disabled = false; }
    };
    $('test-model').addEventListener('click', () => run(false));
    $('model-form').addEventListener('submit', (event) => {
      event.preventDefault();
      if ($('view-model-advanced').classList.contains('active')) { saveAdvanced(); return; }
      void run(true);
    });
    reset(); return { reset, edit, read, prepareAdvanced };
  };
})();

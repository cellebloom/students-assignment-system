/* Web comparison page: search a submission's long sentences online. */
(function (window, $) {
  'use strict';

  var statusText = { completed: '已完成', failed: '失败', running: '执行中', pending: '待执行' };

  function percent(score) { return (score * 100).toFixed(1) + '%'; }

  function show(data) {
    var $result = $('#web-compare-result').empty();
    var $summary = $('<section class="card mb-3">').appendTo($result);
    var $body = $('<div class="card-body">').appendTo($summary);
    $('<h5>').text('网上比对 #' + data.id + ' · ' + (statusText[data.status] || data.status)).appendTo($body);
    $('<p>').text('检索 ' + data.checked_sentences + ' 个句子 · 相似结果 ' + data.hit_count +
      ' 条 · 达到阈值 ' + data.flagged_count + ' 条 · 阈值 ' + percent(data.threshold)).appendTo($body);
    if (data.summary) $('<p class="text-muted small mb-0">').text(data.summary).appendTo($body);
    if (data.error) {
      $('<div class="alert alert-warning mt-3">').text(data.error).appendTo($result);
      return;
    }
    if (!data.hits.length) {
      $('<div class="similarity-empty">').text(data.status === 'completed' ?
        '未在搜索结果中发现与句子重合的内容。' : '任务尚未产生结果。').appendTo($result);
      return;
    }
    $('<p class="text-muted">').text('下方按句子占比从高到低排列；点击标题可打开来源页面。').appendTo($result);
    data.hits.forEach(function (hit) {
      var $card = $('<section class="card mb-2' + (hit.flagged ? ' border-warning' : '') + '">').appendTo($result);
      var $b = $('<div class="card-body">').appendTo($card);
      $('<span class="badge ' + (hit.flagged ? 'text-bg-warning' : 'text-bg-secondary') + ' me-2">')
        .text('句子重合 ' + percent(hit.score)).appendTo($b);
      $('<a class="fw-semibold" target="_blank" rel="noopener noreferrer">').attr('href', hit.url)
        .text(hit.title || hit.url).appendTo($b);
      $('<p class="small text-muted mt-2 mb-1">').text('原句：' + hit.sentence).appendTo($b);
      $('<p class="small mb-0">').text('摘要：' + hit.snippet).appendTo($b);
    });
  }

  function fail(error) {
    $('#web-compare-result').empty().append($('<div class="alert alert-danger">').text(error.message || '请求失败'));
  }

  $('#run-web-compare').on('click', function () {
    var versionId = Number($('#web-version').val());
    if (!versionId) return;
    var $button = $(this).prop('disabled', true);
    $('#web-compare-result').empty().append($('<div class="similarity-empty">').text('正在检索，请稍候…'));
    Api.post('/api/v1/assignments/' + window.ASSIGNMENT_ID + '/web-compare/', {
      version_id: versionId, threshold: Number($('#web-threshold').val()) / 100
    })
      .then(function (task) { return Api.post('/api/v1/web-compare/' + task.id + '/run/', {}); })
      .then(function (task) { window.location.assign(window.location.pathname + '?task=' + task.id); })
      .catch(fail)
      .always(function () { $button.prop('disabled', false); });
  });

  if (window.WEB_TASK_ID) {
    Api.get('/api/v1/web-compare/' + window.WEB_TASK_ID + '/').then(show).catch(fail);
  }
})(window, jQuery);

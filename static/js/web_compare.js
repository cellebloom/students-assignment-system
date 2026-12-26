/* Web comparison page: search a submission's long sentences online. */
(function (window, $) {
  'use strict';

  var statusText = { completed: '已完成', failed: '失败', running: '执行中', pending: '待执行' };

  function percent(score) { return (score * 100).toFixed(1) + '%'; }

  function safeHref(url) {
    return /^https?:\/\//i.test(url || '') ? url : '';
  }

  function sourceCard(source) {
    var $card = $('<section class="card mb-2' + (source.flagged ? ' border-warning' : '') + '">');
    var $b = $('<div class="card-body">').appendTo($card);
    $('<span class="badge ' + (source.flagged ? 'text-bg-warning' : 'text-bg-secondary') + ' me-2">')
      .text('来源最高重合 ' + percent(source.max_score)).appendTo($b);
    $('<a class="fw-semibold" target="_blank" rel="noopener noreferrer">')
      .attr('href', safeHref(source.url))
      .text(source.title || source.url).appendTo($b);
    $('<p class="small text-muted mt-2 mb-1">')
      .text('命中 ' + (source.matches ? source.matches.length : 0) + ' 条记录 · ' +
        (source.sentence_count || 0) + ' 个句子 · 平均 ' + percent(source.average_score)).appendTo($b);
    (source.matches || []).forEach(function (match) {
      var $m = $('<div class="border-top pt-2 mt-2">').appendTo($b);
      $('<span class="badge ' + (match.flagged ? 'text-bg-warning' : 'text-bg-secondary') + ' me-2">')
        .text('句子重合 ' + percent(match.score)).appendTo($m);
      $('<span class="small text-muted">').text('原句：' + match.sentence).appendTo($m);
      $('<p class="small mb-0 mt-1">').text('摘要：' + (match.snippet || source.snippet || '')).appendTo($m);
    });
    return $card;
  }

  function show(data) {
    var $result = $('#web-compare-result').empty();
    var $summary = $('<section class="card mb-3">').appendTo($result);
    var $body = $('<div class="card-body">').appendTo($summary);
    $('<h5>').text('网上比对 #' + data.id + ' · ' + (statusText[data.status] || data.status)).appendTo($body);
    $('<p>').text('检索 ' + data.checked_sentences + ' 个句子 · 匹配记录 ' + data.hit_count +
      ' 条 · 去重来源 ' + (data.source_count || 0) + ' 个 · 命中句子 ' + (data.matched_sentence_count || 0) +
      ' 个 · 达到阈值 ' + data.flagged_count + ' 条 · 阈值 ' + percent(data.threshold)).appendTo($body);
    if (data.status === 'completed' && data.hit_count) {
      $('<p class="small text-muted mb-0">').text('最高匹配 ' + percent(data.max_score) +
        ' · 平均匹配 ' + percent(data.average_score) + '（按匹配记录计算）').appendTo($body);
    }
    if (data.summary) $('<p class="text-muted small mb-0">').text(data.summary).appendTo($body);
    if (data.error) {
      $('<div class="alert alert-warning mt-3">').text(data.error).appendTo($result);
      return;
    }
    if (!data.hit_count) {
      $('<div class="similarity-empty">').text(data.status === 'completed' ?
        '未在搜索结果中发现与句子重合的内容。' : '任务尚未产生结果。').appendTo($result);
      return;
    }
    $('<p class="text-muted">').text('下方按来源聚合：同一网址的多个命中合并为一个来源，来源内保留每个命中的原句与分数。').appendTo($result);
    var sources = data.sources || [];
    if (sources.length) {
      sources.forEach(function (source) {
        $result.append(sourceCard(source));
      });
    } else {
      data.hits.forEach(function (hit) {
        var $card = $('<section class="card mb-2' + (hit.flagged ? ' border-warning' : '') + '">').appendTo($result);
        var $b = $('<div class="card-body">').appendTo($card);
        $('<span class="badge ' + (hit.flagged ? 'text-bg-warning' : 'text-bg-secondary') + ' me-2">')
          .text('句子重合 ' + percent(hit.score)).appendTo($b);
        $('<a class="fw-semibold" target="_blank" rel="noopener noreferrer">')
          .attr('href', safeHref(hit.url)).text(hit.title || hit.url).appendTo($b);
        $('<p class="small text-muted mt-2 mb-1">').text('原句：' + hit.sentence).appendTo($b);
        $('<p class="small mb-0">').text('摘要：' + hit.snippet).appendTo($b);
      });
    }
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

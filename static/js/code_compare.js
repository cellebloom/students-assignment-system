/* Code comparison page: local code similarity between programming submissions.
   All rendered content uses .text() (no HTML injection from source code). */
$(function () {
  var statusText = { completed: '已完成', failed: '失败', running: '执行中', pending: '待执行' };

  function percent(score) { return (score * 100).toFixed(1) + '%'; }

  function studentLabel(member) {
    return member.name + '（' + member.student + '）· ' + member.filename + ' · v' + member.version_no;
  }

  function resultCard(row) {
    var $card = $('<section class="card mb-3' + (row.flagged ? ' border-warning' : '') + '">');
    var $body = $('<div class="card-body">').appendTo($card);
    $('<span class="badge ' + (row.flagged ? 'text-bg-warning' : 'text-bg-secondary') + ' me-2">')
      .text('相似度 ' + percent(row.score)).appendTo($body);
    $('<span class="small text-muted me-2">').text('Jaccard ' + percent(row.jaccard)).appendTo($body);
    $('<span class="badge text-bg-info">').text('证据等级：本地代码相似').appendTo($body);
    $('<p class="mt-2 mb-1">').text(studentLabel(row.left)).appendTo($body);
    $('<p class="mb-1">').text(studentLabel(row.right)).appendTo($body);
    if (row.fragments && row.fragments.length) {
      $('<h6 class="mt-3">').text('匹配代码片段（原文件行号）').appendTo($body);
      row.fragments.forEach(function (fragment) {
        var $fragment = $('<div class="border rounded p-2 mt-2">').appendTo($body);
        $('<div class="small text-muted">').text('片段 token 数 ' + fragment.token_count).appendTo($fragment);
        $('<pre class="small mb-1" style="white-space:pre-wrap">').text(
          '左：第 ' + fragment.left_start_line + '–' + fragment.left_end_line + ' 行\n' +
          fragment.left_preview
        ).appendTo($fragment);
        $('<pre class="small mb-0" style="white-space:pre-wrap">').text(
          '右：第 ' + fragment.right_start_line + '–' + fragment.right_end_line + ' 行\n' +
          fragment.right_preview
        ).appendTo($fragment);
      });
    } else {
      $('<p class="small text-muted mt-2 mb-0">').text('该配对未定位到具体片段。').appendTo($body);
    }
    return $card;
  }

  function show(data) {
    var $result = $('#code-check-result').empty();
    var $summary = $('<section class="card mb-3">').appendTo($result);
    var $body = $('<div class="card-body">').appendTo($summary);
    $('<h5>').text('代码查重任务 #' + data.id + ' · ' + (statusText[data.status] || data.status)).appendTo($body);
    var failed = data.items.filter(function (item) { return item.status === 'failed'; });
    var skipped = data.items.filter(function (item) { return item.status === 'skipped'; });
    var eligible = data.items.filter(function (item) { return item.status === 'pending'; });
    var languages = {};
    data.items.forEach(function (item) {
      if (item.language) { languages[item.language] = true; }
    });
    $('<p>').text('参与比较 ' + data.eligible_count + ' 份提交 · 排除 ' + data.skipped_count +
      ' 份提交 · 解析失败 ' + data.failed_count + ' 份 · 阈值 ' + percent(data.threshold) +
      (Object.keys(languages).length ? ' · 涉及语言：' + Object.keys(languages).join('、') : '')).appendTo($body);
    if (data.summary) $('<p class="small text-muted">').text(data.summary).appendTo($body);
    if (data.error) $('<div class="alert alert-warning mt-2">').text(data.error).appendTo($body);
    if (skipped.length) {
      var $skip = $('<details class="alert alert-warning mt-2">').appendTo($body);
      $('<summary>').text(skipped.length + ' 份提交被排除（代码/不支持类型或数量不足）').appendTo($skip);
      skipped.forEach(function (item) {
        $('<div class="small mt-1">').text(item.name + '（' + item.student + '）· ' + item.filename + ' · ' + item.error).appendTo($skip);
      });
    }
    if (failed.length) {
      var $failure = $('<details class="alert alert-warning mt-2">').appendTo($body);
      $('<summary>').text(failed.length + ' 份提交解析失败').appendTo($failure);
      failed.forEach(function (item) {
        $('<div class="small mt-1">').text(item.name + '（' + item.student + '）· ' + item.filename + ' · ' + item.error).appendTo($failure);
      });
    }
    $('<div class="alert alert-info mt-2 mb-0 small">').text(data.evidence_note).appendTo($body);

    if (!data.results.length) {
      var $empty = $('<div class="similarity-empty mt-3">').appendTo($result);
      $empty.text(data.status === 'completed' ?
        '未发现达到阈值的代码相似配对。' : '任务尚未产生结果。');
      return;
    }
    $('<h4 class="mt-3 mb-2">').text('相似代码配对（' + data.results.length + ' 对）').appendTo($result);
    data.results.forEach(function (row) { $result.append(resultCard(row)); });
  }

  function fail(error) {
    $('#code-check-result').empty().append($('<div class="alert alert-danger">').text(error.message || '请求失败'));
  }

  $('#run-code-check').on('click', function () {
    var input = document.getElementById('code-threshold');
    if (!input.reportValidity()) return;
    var $button = $(this).prop('disabled', true);
    $('#code-check-result').empty().append($('<div class="similarity-empty">').text('正在比较代码，请勿重复提交…'));
    Api.post('/api/v1/assignments/' + window.ASSIGNMENT_ID + '/code-compare/', {
      threshold: Number(input.value) / 100
    })
      .then(function (data) {
        if (data.status === 'failed') {
          window.location.assign(window.location.pathname + '?task=' + data.id);
          return null;
        }
        return Api.post('/api/v1/code-compare/' + data.id + '/run/', {});
      })
      .then(function (data) {
        if (data && data.id) {
          window.location.assign(window.location.pathname + '?task=' + data.id);
        }
      })
      .catch(fail)
      .always(function () { $button.prop('disabled', false); });
  });

  if (window.CODE_TASK_ID) {
    Api.get('/api/v1/code-compare/' + window.CODE_TASK_ID + '/').then(show).catch(fail);
  }
});

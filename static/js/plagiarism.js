$(function () {
  var base = '/api/v1/assignments/' + window.ASSIGNMENT_ID + '/plagiarism-tasks/';
  var statusText = { completed: '已完成', failed: '失败', running: '执行中', pending: '待执行' };

  function percent(score) {
    return (score * 100).toFixed(2) + '%';
  }

  function memberLabel(member) {
    return member.name + '（' + member.student + '）';
  }

  function groupCard(group, index) {
    var $card = $('<section class="card mb-3">');
    var $body = $('<div class="card-body">').appendTo($card);
    $('<h5>').text('第 ' + (index + 1) + ' 组 · ' + group.members.length + ' 人').appendTo($body);
    $('<p class="mb-2">').text(group.members.map(memberLabel).join('、')).appendTo($body);
    $('<span class="badge text-bg-warning me-2">').text(
      group.all_pairs_flagged ? '组内两两均达到阈值' : '部分成员间存在高相似关系'
    ).appendTo($body);
    $('<span class="small text-muted">').text(
      '达到阈值 ' + group.flagged_count + ' / ' + group.possible_count +
      ' 对 · 组内相似度 ' + percent(group.min_score) + '–' + percent(group.max_score)
    ).appendTo($body);
    var $details = $('<details class="mt-3">').appendTo($body);
    $('<summary class="text-primary fw-semibold">').text('查看组内相似度矩阵').appendTo($details);
    var $wrap = $('<div class="table-responsive mt-3">').appendTo($details);
    var $table = $('<table class="table table-bordered table-sm align-middle text-center">').appendTo($wrap);
    var $head = $('<tr>').appendTo($('<thead>').appendTo($table));
    $('<th scope="col">').text('学生').appendTo($head);
    group.members.forEach(function (member) {
      $('<th scope="col" class="text-nowrap">').text(memberLabel(member)).appendTo($head);
    });
    var $tbody = $('<tbody>').appendTo($table);
    group.matrix.forEach(function (row, i) {
      var $row = $('<tr>').appendTo($tbody);
      $('<th scope="row" class="text-nowrap">').text(memberLabel(group.members[i])).appendTo($row);
      row.forEach(function (cell, j) {
        var $cell = $('<td class="text-nowrap">').appendTo($row);
        if (i === j) {
          $cell.addClass('table-light').text('—');
        } else if (!cell) {
          $cell.text('未比较');
        } else if (cell.flagged && cell.comparison_url) {
          $cell.addClass('table-warning');
          $('<a class="fw-semibold">').attr('href', cell.comparison_url)
            .attr('aria-label', group.members[i].name + '与' + group.members[j].name + '相似度' + percent(cell.score) + '，查看全文对比')
            .text(percent(cell.score)).appendTo($cell);
        } else {
          $cell.addClass('text-muted').text(percent(cell.score));
        }
      });
    });
    $('<p class="small text-muted mb-0">').text('黄色单元格达到提醒阈值，点击数值可查看双栏全文及相似片段。').appendTo($details);
    $details.prop('open', group.members.length <= 6);
    return $card;
  }

  function show(data) {
    var $result = $('#check-result').empty();
    var groups = data.groups || [];
    var failed = data.items.filter(function (item) { return item.status === 'failed'; });
    var parsed = data.items.filter(function (item) { return item.status === 'success'; }).length;
    var involved = groups.reduce(function (count, group) { return count + group.members.length; }, 0);
    var $summary = $('<section class="card mb-3">').appendTo($result);
    var $body = $('<div class="card-body">').appendTo($summary);
    $('<h5>').text('任务 #' + data.id + ' · ' + (statusText[data.status] || data.status)).appendTo($body);
    $('<p>').text('本次提交 ' + data.items.length + ' 人 · 成功解析 ' + parsed +
      ' 人 · 共比较 ' + data.checked_pairs + ' 对 · 提醒阈值 ' + percent(data.threshold)).appendTo($body);
    $('<p class="fw-semibold mb-0">').text(
      '发现 ' + groups.length + ' 个可疑分组 · 涉及 ' + involved + ' 人 · ' + data.suspicious_count + ' 对达到阈值'
    ).appendTo($body);
    if (data.error) $('<div class="alert alert-warning mt-3">').text(data.error).appendTo($result);
    if (failed.length) {
      var $failure = $('<details class="alert alert-warning">').appendTo($result);
      $('<summary>').text(failed.length + ' 份文件解析失败，未纳入比较').appendTo($failure);
      failed.forEach(function (item) {
        $('<div class="small mt-2">').text(memberLabel(item) + ' · ' + item.filename + ' · ' + item.error).appendTo($failure);
      });
    }
    if (!groups.length) {
      $('<div class="similarity-empty">').text(data.status === 'completed' ?
        '未发现达到提醒阈值的高相似配对。' : '任务尚未产生结果。').appendTo($result);
      return;
    }
    $('<h4 class="mt-4 mb-2">').text('高相似作业分组').appendTo($result);
    $('<p class="text-muted">').text(
      '按达到阈值的配对建立关联组。同组学生之间可能存在低相似度，具体关系请以矩阵为准。相似度仅供教师复核。'
    ).appendTo($result);
    groups.forEach(function (group, index) { $result.append(groupCard(group, index)); });
  }

  function fail(error) {
    $('#check-result').empty().append($('<div class="alert alert-danger">').text(error.message || '请求失败'));
  }

  $('#run-check').on('click', function () {
    var input = document.getElementById('threshold');
    if (!input.reportValidity()) return;
    $('#run-check').prop('disabled', true);
    $('#check-result').empty().append($('<div class="similarity-empty">').text('正在提取文本并比较，请勿重复提交…'));
    Api.post(base, {threshold: Number(input.value) / 100})
      .then(function (data) { return Api.post('/api/v1/plagiarism-tasks/' + data.id + '/run/', {}); })
      .then(function (data) { window.location.assign(window.location.pathname + '?task=' + data.id); })
      .catch(fail)
      .always(function () { $('#run-check').prop('disabled', false); });
  });
  if (window.PLAGIARISM_TASK_ID) {
    Api.get('/api/v1/plagiarism-tasks/' + window.PLAGIARISM_TASK_ID + '/').then(show).catch(fail);
  }
});

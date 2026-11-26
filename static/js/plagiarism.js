$(function () {
  if (!window.IS_TEACHER) return;

  var base = '/api/v1/assignments/' + window.ASSIGNMENT_ID + '/plagiarism-tasks/';

  function resultCard(result) {
    var $card = $('<article class="suspicious-pair">');
    var $top = $('<div class="suspicious-pair-top">').appendTo($card);
    var $names = $('<div>').appendTo($top);
    $('<span class="risk-label">').text('高相似风险').appendTo($names);
    $('<h6>').text(result.left.name + ' 与 ' + result.right.name).appendTo($names);
    $('<p>').text(result.left.filename + '  ↔  ' + result.right.filename).appendTo($names);
    $('<strong class="similarity-score">').text((result.score * 100).toFixed(2) + '%').appendTo($top);

    var $actions = $('<div class="suspicious-actions">').appendTo($card);
    $('<span>').text('此结果只表示文本相似，需要教师结合上下文判断。').appendTo($actions);
    $('<a class="btn btn-sm btn-outline-primary">')
      .attr('href', result.comparison_url)
      .text('查看相似片段')
      .appendTo($actions);
    return $card;
  }

  function show(data) {
    var $result = $('#check-result').empty();
    var failed = data.items.filter(function (item) { return item.status === 'failed'; });

    $('<div class="check-summary">')
      .append($('<div>').append(
        $('<strong>').text(data.status === 'completed' ? '查重完成' : '任务状态：' + data.status),
        $('<p>').text('共比较 ' + (data.checked_pairs || 0) + ' 组，发现 ' + (data.suspicious_count || 0) + ' 组达到 ' + (data.threshold * 100).toFixed(0) + '% 提醒阈值')
      ))
      .append($('<span class="status-pill ' + (data.status === 'completed' ? 'green' : 'amber') + '">').text(data.status))
      .appendTo($result);

    if (data.error) $('<div class="alert alert-warning mt-3">').text(data.error).appendTo($result);
    if (failed.length) {
      $('<div class="parse-warning">')
        .text(failed.length + ' 份文件解析失败，未纳入本次比较。')
        .appendTo($result);
    }

    var $list = $('<div class="suspicious-list">').appendTo($result);
    if (!data.results.length) {
      $('<div class="similarity-empty">')
        .text(data.status === 'completed' ? '未发现达到提醒阈值的高相似配对。' : '任务尚未产生结果。')
        .appendTo($list);
      return;
    }
    data.results.forEach(function (item) { $list.append(resultCard(item)); });
  }

  function fail(error) {
    $('#check-result').empty().append(
      $('<div class="alert alert-danger">').text(error.message || '请求失败')
    );
  }

  $('#run-check').on('click', function () {
    $('#run-check').prop('disabled', true);
    $('#check-result').empty().append($('<div class="similarity-empty">').text('正在提取文本并计算，请勿重复提交…'));
    Api.post(base, {threshold: Number($('#threshold').val())})
      .then(function (data) { return Api.post('/api/v1/plagiarism-tasks/' + data.id + '/run/', {}); })
      .then(show)
      .catch(fail)
      .always(function () { $('#run-check').prop('disabled', false); });
  });

  $('#load-check').on('click', function () {
    Api.get(base).then(function (items) {
      if (!items.length) {
        $('#check-result').empty().append($('<div class="similarity-empty">').text('尚无查重任务'));
        return;
      }
      return Api.get('/api/v1/plagiarism-tasks/' + items[0].id + '/').then(show);
    }).catch(fail);
  });
  if (window.location.hash === '#check-result') $('#load-check').trigger('click');
});

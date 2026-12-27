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
    // Keep an explicit entry to the full-text comparison above the matrix.
    var pairs = [];
    group.matrix.forEach(function (row, i) {
      row.forEach(function (cell, j) {
        if (j > i && cell && cell.flagged && cell.comparison_url) {
          pairs.push({
            label: memberLabel(group.members[i]) + ' 与 ' + memberLabel(group.members[j]),
            score: cell.score,
            url: cell.comparison_url,
            reviewUrl: cell.review_url,
            reviewStates: cell.review_states || []
          });
        }
      });
    });
    pairs.sort(function (a, b) { return b.score - a.score; });
    var $actions = $('<div class="mt-3 border-top pt-3">').appendTo($body);
    $('<h6>').text('查看相似片段（黄色高亮）').appendTo($actions);
    if (pairs.length <= 15) {
      pairs.forEach(function (pair) {
        var $row = $('<div class="d-flex flex-wrap align-items-center justify-content-between gap-2 py-2">').appendTo($actions);
        var $label = $('<div>').appendTo($row);
        $('<span>').text(pair.label + ' · ' + percent(pair.score)).appendTo($label);
        var states = pair.reviewStates.map(function (state) {
          return { confirmed: '已认定抄袭', dismissed: '排除嫌疑', withdrawn: '待复核', pending: '待复核' }[state];
        });
        if (states.length) $('<small class="d-block text-muted">').text(states.join(' / ')).appendTo($label);
        var $buttons = $('<div class="d-flex gap-2">').appendTo($row);
        $('<a class="btn btn-sm btn-outline-primary">').attr('href', pair.url)
          .attr('aria-label', '查看相似片段：' + pair.label).text('查看相似片段').appendTo($buttons);
        $('<a class="btn btn-sm btn-outline-danger">').attr('href', pair.reviewUrl).text('人工复核 / 判为抄袭').appendTo($buttons);
      });
    } else {
      var $row = $('<div class="d-flex flex-wrap align-items-end gap-2">').appendTo($actions);
      var $field = $('<div class="flex-grow-1">').appendTo($row);
      var selectId = 'compare-pair-' + index;
      $('<label class="form-label">').attr('for', selectId).text('选择两位学生').appendTo($field);
      var $select = $('<select class="form-select">').attr('id', selectId).appendTo($field);
      pairs.forEach(function (pair) {
        $('<option>').val(pair.url).text(pair.label + ' · ' + percent(pair.score)).appendTo($select);
      });
      var $button = $('<a class="btn btn-primary">').attr('href', $select.val())
        .text('查看相似片段').appendTo($row);
      var $review = $('<a class="btn btn-outline-danger">').attr('href', pairs[0].reviewUrl)
        .text('人工复核').appendTo($row);
      $select.on('change', function () {
        $button.attr('href', $select.val());
        $review.attr('href', pairs[this.selectedIndex].reviewUrl);
      });
    }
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
    $details.prop('open', group.members.length <= 6);
    return $card;
  }

  function historyResult(hit) {
    var $card = $('<section class="card mb-2 border-warning">');
    var $body = $('<div class="card-body">').appendTo($card);
    $('<span class="badge text-bg-warning me-2">').text(percent(hit.score)).appendTo($body);
    $('<span class="fw-semibold">').text(
      memberLabel(hit.left) + ' · ' + hit.left.semester + ' 与 ' + memberLabel(hit.right) + ' · ' + hit.right.semester
    ).appendTo($body);
    $('<div class="small text-muted mt-2 mb-1">').text(hit.right.assignment).appendTo($body);
    if (hit.comparison_url) {
      $('<a class="btn btn-sm btn-outline-primary">').attr('href', hit.comparison_url).text('查看相似片段').appendTo($body);
    }
    return $card;
  }

  function historySection(data) {
    var hits = data.history_results || [];
    if (!data.include_history) return '';
    var $section = $('<section class="card mb-3">');
    var $body = $('<div class="card-body">').appendTo($section);
    $('<h5>').text('与往年同课程作业比对').appendTo($body);
    if (data.history_range) {
      $('<div class="small text-muted mb-2">').text(data.history_range === 'recent' ? '近 3 个学年' : '全部历史').appendTo($body);
    }
    if (!hits.length) {
      var emptyMessage = data.history_count ? '未发现达到阈值的往年相似内容。' : '所选范围内暂无可比对的往年提交。';
      $('<div class="similarity-empty">').text(emptyMessage).appendTo($body);
      return $section;
    }
    hits.forEach(function (hit) { $body.append(historyResult(hit)); });
    return $section;
  }

  function show(data) {
    var $result = $('#check-result').empty();
    var groups = data.groups || [];
    var currentItems = data.items.filter(function (item) { return item.scope !== 'history'; });
    var failed = currentItems.filter(function (item) { return item.status === 'failed'; });
    var skipped = data.items.filter(function (item) { return item.status === 'skipped'; });
    var skippedUnsupported = skipped.filter(function (item) {
      return (item.error || '').indexOf('unsupported_type') === 0;
    });
    var skippedInsufficient = skipped.filter(function (item) {
      return (item.error || '').indexOf('insufficient_comparable_submissions') === 0;
    });
    var parsed = currentItems.filter(function (item) { return item.status === 'success'; }).length;
    var involved = groups.reduce(function (count, group) { return count + group.members.length; }, 0);
    var $summary = $('<section class="card mb-3">').appendTo($result);
    var $body = $('<div class="card-body">').appendTo($summary);
    $('<h5>').text('任务 #' + data.id + ' · ' + (statusText[data.status] || data.status)).appendTo($body);
    var currentCount = data.current_count != null ? data.current_count : currentItems.length;
    var historyNote = data.include_history ? ' · 往年参考 ' + (data.history_count || 0) + ' 份' : '';
    var skippedNote = skipped.length ? ' · 排除 ' + skipped.length + ' 份提交' : '';
    $('<p>').text('本次提交 ' + currentCount + ' 份提交' + historyNote + skippedNote +
      ' · 成功解析 ' + parsed + ' 份提交 · 共比较 ' + data.checked_pairs +
      ' 对 · 提醒阈值 ' + percent(data.threshold)).appendTo($body);
    $('<p class="fw-semibold mb-0">').text(
      '发现 ' + groups.length + ' 个可疑分组 · 涉及 ' + involved + ' 人 · ' + data.suspicious_count + ' 对达到阈值'
    ).appendTo($body);
    if (data.error) $('<div class="alert alert-warning mt-3">').text(data.error).appendTo($result);
    if (skippedUnsupported.length) {
      var $unsupported = $('<details class="alert alert-warning">').appendTo($result);
      $('<summary>').text(skippedUnsupported.length + ' 份提交不参与文本查重（代码/不支持类型）').appendTo($unsupported);
      skippedUnsupported.forEach(function (item) {
        $('<div class="small mt-2">').text(memberLabel(item) + ' · ' + item.filename + ' · ' + item.error).appendTo($unsupported);
      });
    }
    if (skippedInsufficient.length) {
      var $insufficient = $('<details class="alert alert-warning">').appendTo($result);
      $('<summary>').text(skippedInsufficient.length + ' 份提交因可比较数量不足未参与本次比较').appendTo($insufficient);
      skippedInsufficient.forEach(function (item) {
        $('<div class="small mt-2">').text(memberLabel(item) + ' · ' + item.filename + ' · ' + item.error).appendTo($insufficient);
      });
    }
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
      var $historyEmpty = historySection(data);
      if ($historyEmpty) $result.append($historyEmpty);
      return;
    }
    $('<h4 class="mt-4 mb-2">').text('高相似作业分组').appendTo($result);
    $('<p class="text-muted">').text(
      '同组内的相似度可能低于阈值，以对比矩阵为准。'
    ).appendTo($result);
    groups.forEach(function (group, index) { $result.append(groupCard(group, index)); });
    var $history = historySection(data);
    if ($history) $result.append($history);
  }

  function fail(error) {
    $('#check-result').empty().append($('<div class="alert alert-danger">').text(error.message || '请求失败'));
  }

  $('#run-check').on('click', function () {
    var input = document.getElementById('threshold');
    if (!input.reportValidity()) return;
    var historyRange = document.getElementById('history-range');
    $('#run-check').prop('disabled', true);
    $('#check-result').empty().append($('<div class="similarity-empty">').text('正在提取文本并比较，请勿重复提交…'));
    var payload = {threshold: Number(input.value) / 100};
    if (historyRange) payload.history_range = historyRange.value;
    Api.post(base, payload)
      .then(function (data) {
        // A task created as failed (e.g. insufficient comparable submissions)
        // must not be run: show its report with skipped details directly.
        if (data.status === 'failed') {
          window.location.assign(window.location.pathname + '?task=' + data.id);
          return null;
        }
        return Api.post('/api/v1/plagiarism-tasks/' + data.id + '/run/', {});
      })
      .then(function (data) {
        if (data && data.id) {
          window.location.assign(window.location.pathname + '?task=' + data.id);
        }
      })
      .catch(fail)
      .always(function () { $('#run-check').prop('disabled', false); });
  });
  if (window.PLAGIARISM_TASK_ID) {
    Api.get('/api/v1/plagiarism-tasks/' + window.PLAGIARISM_TASK_ID + '/').then(show).catch(fail);
  }
});

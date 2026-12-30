/* Admin account management page (FR02): list, filter, create, role change, enable/disable. */
(function (window, $) {
  'use strict';

  var page = 1;
  var roleLabels = window.ROLE_LABELS || {};
  var currentUserId = window.CURRENT_USER_ID;
  var ACCOUNT_ROLES = ['admin', 'teacher', 'assistant', 'student'];

  function query() {
    return {
      page: page,
      search: ($('#filter-search').val() || '').trim(),
      role: $('#filter-role').val() || ''
    };
  }

  function loadAccounts() {
    Api.get('/api/v1/users/', query())
      .then(function (data) {
        var rows = data.items || [];
        $('#account-count').text('共 ' + data.total + ' 个账号');
        var pages = Math.max(1, Math.ceil(data.total / data.page_size));
        $('#account-page-info').text('第 ' + data.page + ' / ' + pages + ' 页');
        $('#account-prev').prop('disabled', data.page <= 1);
        $('#account-next').prop('disabled', data.page >= pages);
        if (!rows.length) {
          $('#account-rows').html('<tr><td colspan="6" class="text-muted p-3">没有符合条件的账号</td></tr>');
          return;
        }
        $('#account-rows').html(rows.map(function (item) {
          var options = ACCOUNT_ROLES.map(function (role) {
            return '<option value="' + role + '"' + (item.role === role ? ' selected' : '') + '>' +
              (roleLabels[role] || role) + '</option>';
          }).join('');
          var isSelf = item.id === currentUserId;
          var statusBadge = item.is_active
            ? '<span class="badge bg-success">启用</span>'
            : '<span class="badge bg-secondary">已停用</span>';
          var actions = '<select class="form-select form-select-sm account-role" data-user="' + item.id +
              '" aria-label="调整角色" style="width:auto">' + options + '</select>';
          actions += ' <button type="button" class="btn btn-sm ' + (item.is_active ? 'btn-outline-danger' : 'btn-outline-success') +
              ' account-toggle" data-user="' + item.id + '" data-active="' + (item.is_active ? '1' : '0') + '"' +
              (isSelf && item.is_active ? ' disabled title="不能停用当前登录的管理员账号"' : '') + '>' +
              (item.is_active ? '停用' : '启用') + '</button>';
          if (item.role !== 'admin') actions += ' <a class="btn btn-sm btn-outline-primary" href="/accounts/' + item.id + '/edit/">编辑</a>';
          return '<tr>' +
            '<td>' + Api.escape(item.username) + (isSelf ? ' <span class="badge bg-info">当前账号</span>' : '') + '</td>' +
            '<td>' + Api.escape(item.display_name) + '</td>' +
            '<td>' + Api.escape(roleLabels[item.role] || item.role) + '</td>' +
            '<td>' + statusBadge + '</td>' +
            '<td>' + Api.escape(Api.formatDateTime(item.date_joined)) + '</td>' +
            '<td class="text-nowrap">' + actions + '</td>' +
            '</tr>';
        }).join(''));
      })
      .catch(function (err) {
        $('#account-rows').html('<tr><td colspan="6" class="text-muted p-3">账号列表加载失败，请刷新重试</td></tr>');
        Api.showAlert('#account-alert', err.message);
      });
  }

  function patchAccount(userId, payload, onSuccess, onError) {
    Api.patch('/api/v1/users/' + userId + '/', payload)
      .then(function () { Api.hideAlert('#account-alert'); loadAccounts(); })
      .catch(function (err) { onError(err); });
  }

  $(function () {
    var params = new URLSearchParams(window.location.search);
    if (ACCOUNT_ROLES.includes(params.get('role'))) $('#filter-role').val(params.get('role'));
    loadAccounts();

    $('#account-filter').on('submit', function (event) {
      event.preventDefault();
      page = 1;
      loadAccounts();
    });

    $('#account-prev').on('click', function () { page -= 1; loadAccounts(); });
    $('#account-next').on('click', function () { page += 1; loadAccounts(); });

    $('#btn-new-account').on('click', function () {
      Api.hideAlert('#account-form-error');
      $('#new-account-username, #new-account-name, #new-account-password').val('');
      $('#new-account-role').val('student');
      $('#account-modal').modal('show');
    });

    if (params.has('new')) $('#btn-new-account').trigger('click');

    $('#btn-save-account').on('click', function () {
      Api.hideAlert('#account-form-error');
      var username = ($('#new-account-username').val() || '').trim();
      var password = $('#new-account-password').val() || '';
      if (!username) { Api.showAlert('#account-form-error', '请填写账号'); return; }
      if (password.length < 8) { Api.showAlert('#account-form-error', '初始密码至少 8 位'); return; }
      $(this).prop('disabled', true);
      Api.post('/api/v1/users/', {
        username: username,
        display_name: ($('#new-account-name').val() || '').trim(),
        password: password,
        role: $('#new-account-role').val()
      }).then(function () {
        $('#account-modal').modal('hide');
        Api.showAlert('#account-alert', '账号已创建', 'success');
        loadAccounts();
      }).catch(function (err) {
        var details = [];
        function collect(value) {
          if (typeof value === 'string') { details.push(value); }
          else if (value && typeof value === 'object') { Object.keys(value).forEach(function (key) { collect(value[key]); }); }
        }
        collect(err.fields);
        Api.showAlert('#account-form-error', err.message + (details.length ? '：' + details.join('；') : ''));
      }).always(function () { $('#btn-save-account').prop('disabled', false); });
    });

    $(document).on('change', '.account-role', function () {
      var userId = $(this).data('user');
      var role = $(this).val();
      var $select = $(this);
      $select.prop('disabled', true);
      patchAccount(userId, { role: role }, null, function (err) {
        $select.prop('disabled', false);
        Api.showAlert('#account-alert', err.message);
        loadAccounts();
      });
    });

    $(document).on('click', '#account-rows .account-toggle', function () {
      var userId = $(this).data('user');
      var wasActive = String($(this).data('active')) === '1';
      if (wasActive && !confirm('确认停用该账号？停用后该账号将无法登录，历史数据保留。')) { return; }
      $(this).prop('disabled', true);
      patchAccount(userId, { is_active: !wasActive }, null, function (err) {
        Api.showAlert('#account-alert', err.message);
        loadAccounts();
      });
    });
  });
})(window, jQuery);

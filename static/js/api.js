/* Shared jQuery helper for the /api/v1 contract (05 §1, §6). */
(function (window, $) {
  'use strict';

  function csrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }

  function buildQuery(params) {
    if (!params) { return ''; }
    var parts = [];
    Object.keys(params).forEach(function (key) {
      var value = params[key];
      if (value === undefined || value === null || value === '') { return; }
      parts.push(encodeURIComponent(key) + '=' + encodeURIComponent(value));
    });
    return parts.length ? '?' + parts.join('&') : '';
  }

  function handleError(xhr) {
    var payload = xhr.responseJSON || {};
    var message = xhr.statusText === 'timeout' ? '加载超时，请检查服务是否运行并刷新重试' :
      (payload.error && payload.error.message) || '请求失败，请稍后重试';
    var fields = (payload.error && payload.error.fields) || {};
    return { status: xhr.status, code: (payload.error && payload.error.code) || 'UNKNOWN', message: message, fields: fields };
  }

  var Api = {
    request: function (method, url, data, options) {
      var settings = {
        url: url,
        method: method,
        dataType: 'json',
        timeout: method === 'GET' ? 15000 : 0,
        headers: { 'X-CSRFToken': csrfToken() }
      };
      if (data !== undefined && data !== null) {
        if (options && options.form) {
          settings.data = data;
          settings.processData = false;
          settings.contentType = false;
        } else {
          settings.data = JSON.stringify(data);
          settings.contentType = 'application/json';
        }
      }
      return $.ajax(settings).then(function (response) {
        return response && Object.prototype.hasOwnProperty.call(response, 'data') ? response.data : response;
      }, function (xhr) {
        if (xhr.status === 401) {
          window.location.href = '/login/';
        }
        return $.Deferred().reject(handleError(xhr)).promise();
      });
    },
    get: function (url, params) { return Api.request('GET', url + buildQuery(params)); },
    post: function (url, data, options) { return Api.request('POST', url, data || {}, options); },
    patch: function (url, data) { return Api.request('PATCH', url, data || {}); },
    del: function (url) { return Api.request('DELETE', url); },
    showAlert: function (selector, message, level) {
      var $el = $(selector);
      $el.removeClass('d-none alert-danger alert-success alert-info alert-warning')
        .addClass('alert-' + (level || 'danger'))
        .text(message);
    },
    hideAlert: function (selector) { $(selector).addClass('d-none').text(''); },
    formatDateTime: function (value, includeSeconds) {
      if (!value) { return '-'; }
      var date = new Date(value);
      if (isNaN(date.getTime())) { return '-'; }
      var parts = {};
      new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'
      }).formatToParts(date).forEach(function (part) { parts[part.type] = part.value; });
      return parts.year + '-' + parts.month + '-' + parts.day + ' ' + parts.hour + ':' + parts.minute +
        (includeSeconds === false ? '' : ':' + parts.second);
    },
    formatBytes: function (bytes) {
      if (!bytes && bytes !== 0) { return '-'; }
      if (bytes < 1024) { return bytes + ' B'; }
      if (bytes < 1024 * 1024) { return (bytes / 1024).toFixed(1) + ' KB'; }
      return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
    },
    escape: function (value) {
      return $('<div>').text(value === null || value === undefined ? '' : String(value)).html();
    }
  };

  window.Api = Api;
})(window, jQuery);

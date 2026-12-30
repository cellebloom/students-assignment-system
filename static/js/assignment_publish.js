(function ($) {
  'use strict';
  $(function () {
    var assignmentToPublish = null;
    var initialTime = '';
    $('#new-exact-match').on('change', function () {
      $('#new-exact-match-options').toggleClass('d-none', !this.checked);
    });

    $(document).on('click', '.btn-publish', function () {
      assignmentToPublish = $(this).data('id');
      initialTime = this.dataset.deadline ? Api.formatDateTime(this.dataset.deadline, false).replace(' ', 'T') : '';
      $('#publish-deadline').val(initialTime);
      var treatment = $(this).data('treatment') || '';
      $('#publish-assignment-title').text('发布作业 · ' + $(this).closest('tr, .assignment-heading').find('.assignment-title').text());
      $('#new-exact-match-treatment').val(treatment);
      $('#new-exact-match').prop('checked', Boolean(treatment)).trigger('change');
      Api.hideAlert('#publish-assignment-error');
      $('#publish-assignment-modal').modal('show');
    });

    $('#publish-assignment-form').on('submit', function (event) {
      event.preventDefault();
      Api.hideAlert('#publish-assignment-error');
      var automatic = $('#new-exact-match').is(':checked');
      var treatment = automatic ? $('#new-exact-match-treatment').val() : '';
      if (automatic && !treatment) {
        Api.showAlert('#publish-assignment-error', '请选择自动处理方式');
        return;
      }
      var deadline = $('#publish-deadline').val();
      var payload = { confirm: true, exact_match_treatment: treatment };
      if (!deadline) {
        Api.showAlert('#publish-assignment-error', '请选择截止时间');
        return;
      }
      if (deadline !== initialTime) payload.deadline = deadline + ':00+08:00';
      $('#btn-confirm-publish').prop('disabled', true);
      Api.post('/api/v1/assignments/' + assignmentToPublish + '/publish/', payload)
        .then(function (data) {
          $('#publish-assignment-modal').modal('hide');
          if (window.ASSIGNMENT_ID) window.location.reload();
          else $(document).trigger('assignment:published', [data]);
        })
        .catch(function (err) { Api.showAlert('#publish-assignment-error', err.message); })
        .always(function () { $('#btn-confirm-publish').prop('disabled', false); });
    });
  });
})(jQuery);

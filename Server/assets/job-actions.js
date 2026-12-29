
// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var disable = function ($button) {
    $button.addClass('disabled').attr('aria-disabled', 'true');
};

/** Ask for confirmation, then delete the job. */
window.confirm_job_delete = function (id) {
    return bootbox.confirm_as_promise('<p>Are you sure you want to delete this job?</p>')
        .then(function () {
            return new Job({id: id}).destroy()
                .fail(function (xhr) { growl_for_xhr(xhr, 'Failed to delete'); });
        });
};

$(document).on('click', '.cancel-job', function (evt) {
    evt.preventDefault();
    var $button = $(evt.currentTarget);
    if ($button.hasClass('disabled'))
        return;
    var id = $button.data('job-id');
    var job = new Job({id: id});
    job.on('cancelled', function () {
        disable($button);
        $.bootstrapGrowl('<h4>Cancelled job</h4> J:' + id, {type: 'success'});
    });
    new JobCancelModal({model: job});
});

})();

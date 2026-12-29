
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

$(document).on('click', '.delete-job', function (evt) {
    evt.preventDefault();
    confirm_job_delete($(evt.currentTarget).data('job-id'))
        .done(function () { window.location = beaker_url_prefix + 'jobs/mine'; });
});

$(document).on('click', '.cancel-recipeset', function (evt) {
    evt.preventDefault();
    var $button = $(evt.currentTarget);
    if ($button.hasClass('disabled'))
        return;
    var id = $button.data('recipeset-id');
    var recipeset = new RecipeSet({id: id, t_id: 'RS:' + id});
    recipeset.on('cancelled', function () {
        disable($button);
        $.bootstrapGrowl('<h4>Cancelled recipe set</h4> RS:' + id, {type: 'success'});
    });
    new RecipeSetCancelModal({model: recipeset});
});

$(document).on('click', '.report-system-problem', function (evt) {
    evt.preventDefault();
    var $button = $(evt.currentTarget);
    new SystemReportProblemModal({
        model: new System({fqdn: $button.data('fqdn')}),
        recipe_id: $button.data('recipe-id'),
    });
});

$(document).on('click', '.release-system', function (evt) {
    evt.preventDefault();
    var $button = $(evt.currentTarget);
    if ($button.hasClass('disabled'))
        return;
    var id = $button.data('recipe-id');
    bootbox.confirm_as_promise('<p>Are you sure you want to release the system?</p>').done(function () {
        disable($button);
        $.ajax({
            url: beaker_url_prefix + 'recipes/' + id + '/watchdog',
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify({kill_time: 0}),
        }).done(function () {
            $.bootstrapGrowl('<h4>Released system</h4> R:' + id, {type: 'success'});
        }).fail(function (xhr) {
            $button.removeClass('disabled').removeAttr('aria-disabled');
            growl_for_xhr(xhr, 'Failed to release system');
        });
    });
});

})();

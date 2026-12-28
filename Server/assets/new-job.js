
// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

/** Form for submitting job XML, loaded from a file or from the job being cloned. */
window.NewJobView = Backbone.View.extend({
    template: JST['new-job'],
    schema_errors_template: JST['job-schema-errors'],
    events: {
        'change input[type=file]': 'load_file',
        'submit form': 'submit',
    },
    initialize: function (options) {
        this.$el.html(this.template({job_xml: options.job_xml}));
        var $button = this.$('.queue-button');
        $button.affix({offset: {top: $button.offset().top}});
        this.set_ignore_errors(false);
    },
    set_ignore_errors: function (ignore_errors) {
        this.ignore_errors = ignore_errors;
        this.$('.queue-button').text(ignore_errors ? 'Queue despite validation errors' : 'Queue');
    },
    show_error: function ($error) {
        this.$('.submit-error').html($error);
        window.scrollTo(0, 0);
    },
    load_file: function (evt) {
        var file = evt.currentTarget.files[0], view = this;
        if (!file)
            return;
        this.$('.submit-error').empty();
        this.set_ignore_errors(false);
        var reader = new FileReader();
        reader.onload = function () {
            var text;
            try {
                text = new TextDecoder('utf-8', {fatal: true}).decode(reader.result);
            } catch (e) {
                view.$('textarea').val('');
                view.show_error($('<div class="alert alert-error"/>')
                    .text('Invalid job XML: the file is not valid UTF-8'));
                return;
            }
            view.$('textarea').val(text);
        };
        reader.readAsArrayBuffer(file);
    },
    submit: function (evt) {
        evt.preventDefault();
        var view = this, $button = this.$('.queue-button').prop('disabled', true);
        this.$('.submit-error').empty();
        $.ajax({
            url: beaker_url_prefix + 'jobs/' +
                (this.ignore_errors ? '?ignore_validation_errors=true' : ''),
            type: 'POST',
            contentType: 'application/xml',
            data: this.$('textarea').val(),
            processData: false,
            dataType: 'json',
        })
            .done(function (job) {
                document.cookie = 'tg_flash="Success! job id: ' + job.id + '"; path=/';
                window.location = beaker_url_prefix + 'jobs/mine';
            })
            .fail(function (xhr) {
                $button.prop('disabled', false);
                var errors = xhr.responseJSON && xhr.responseJSON.errors;
                if (errors) {
                    view.set_ignore_errors(true);
                    view.show_error(view.schema_errors_template({errors: errors}));
                } else {
                    view.show_error(alert_for_xhr(xhr));
                }
            });
    },
});

})();

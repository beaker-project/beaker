// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.TaskUploadView = Backbone.View.extend({
    template: JST['task-upload'],
    events: {
        'submit form': 'submit',
    },
    initialize: function () {
        this.$el.html(this.template());
    },
    submit: function (evt) {
        evt.preventDefault();
        var $button = this.$('button'), $error = this.$('.upload-error').empty();
        $button.button('loading');
        $.ajax({
            url: beaker_url_prefix + 'tasks',
            type: 'POST',
            contentType: false,
            data: new FormData(evt.currentTarget),
            processData: false,
            dataType: 'json',
        })
            .done(function (task) { window.location = beaker_url_prefix + 'tasks/' + task.id; })
            .fail(function (xhr) {
                $button.button('reset');
                $error.append(alert_for_xhr(xhr));
            });
    },
});

})();

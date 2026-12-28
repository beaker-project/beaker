// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

var RESULTS = ['New', 'Pass', 'Warn', 'Fail', 'Panic', 'None', 'Skip'];

var executed_tasks_url = function (entry, result, job_ids) {
    return beaker_url_prefix + 'tasks/executed?' + $.param({
        task: entry.task,
        result: result,
        whiteboard: entry.whiteboard || '',
        arch_id: entry.arch_id,
        job_id: job_ids,
    }, true);
};

var column_key = function (entry) {
    return JSON.stringify([entry.arch, entry.whiteboard]);
};

var report_data = function (matrix) {
    var columns = _.uniq(matrix.entries, false, column_key);
    columns = _.sortBy(_.sortBy(columns, function (column) {
        return column.whiteboard || '';
    }), 'arch');
    var arches = _.map(_.groupBy(columns, 'arch'), function (group, arch) {
        return {name: arch, colspan: group.length};
    });
    var rows = _.map(_.groupBy(matrix.entries, 'task'), function (entries, task) {
        var by_column = _.groupBy(entries, column_key);
        return {task: task, cells: _.map(columns, function (column) {
            var entry = _.first(by_column[column_key(column)] || []);
            if (!entry)
                return [];
            return _.chain(RESULTS).filter(function (result) {
                return entry.results[result];
            }).map(function (result) {
                return {
                    name: result,
                    count: entry.results[result],
                    href: executed_tasks_url(entry, result, matrix.job_ids),
                };
            }).value();
        })};
    });
    return {
        job_count: matrix.job_count,
        job_ids: matrix.job_ids,
        arches: _.sortBy(arches, 'name'),
        columns: columns,
        rows: rows,
    };
};

var as_list = function (value) {
    return _.isUndefined(value) ? [] : [].concat(value);
};

window.JobMatrixView = Backbone.View.extend({
    template: JST['job-matrix'],
    report_template: JST['job-matrix-report'],
    events: {
        'click [name=whiteboard]': 'use_whiteboard',
        'click [name=job_ids]': 'use_job_ids',
        'click #remote_form_do_filter': 'filter_whiteboards',
        'submit form': 'submit',
    },
    initialize: function (options) {
        var params = URI(window.location.href).query(true);
        // browsers convert newlines to CRLF when submitting a form
        this.selected = _.map(as_list(params.whiteboard), function (whiteboard) {
            return (whiteboard || '').replace(/\r\n/g, '\n');
        });
        this.job_ids = _.filter(as_list(params.job_ids).join(' ').split(/\s+/), function (id) {
            return /^\d+$/.test(id);
        });
        this.hide_waived = _.has(params, 'toggle_nacks_on');
        this.$el.html(this.template());
        this.$whiteboard = this.$('[name=whiteboard]');
        this.$job_ids = this.$('[name=job_ids]');
        this.render_whiteboards(options.whiteboards);
        this.$job_ids.val(this.job_ids.join('\n'));
        this.$('[name=toggle_nacks_on]').prop('checked', this.hide_waived);
        if (this.selected.length || this.job_ids.length)
            this.fetch_matrix();
    },
    render_whiteboards: function (entries) {
        var selected = this.selected;
        this.$whiteboard.empty().append(_.map(entries, function (entry) {
            return $('<option/>').val(entry.whiteboard).text(entry.whiteboard)
                .prop('selected', _.contains(selected, entry.whiteboard))[0];
        }));
    },
    use_whiteboard: function () {
        this.$whiteboard.removeClass('unused');
        this.$job_ids.addClass('unused');
    },
    use_job_ids: function () {
        this.$job_ids.removeClass('unused');
        this.$whiteboard.addClass('unused');
    },
    submit: function () {
        this.$('.unused').prop('disabled', true);
    },
    filter_whiteboards: function () {
        var $button = this.$('#remote_form_do_filter'), $status = this.$('.filter-status');
        $status.empty();
        $button.button('loading');
        $.getJSON(beaker_url_prefix + 'job-whiteboards',
                  {q: this.$('#remote_form_whiteboard_filter').val()})
            .always(function () { $button.button('reset'); })
            .done(_.bind(function (data) { this.render_whiteboards(data.entries); }, this))
            .fail(function (xhr) { $status.append(alert_for_xhr(xhr)); });
    },
    fetch_matrix: function () {
        var params = this.selected.length ? {whiteboard: this.selected} : {job_id: this.job_ids};
        if (this.hide_waived)
            params.waived = 'false';
        this.$('.report').html('<i class="fa fa-spinner fa-spin"></i> Loading&hellip;');
        $.getJSON(beaker_url_prefix + 'job-matrix', $.param(params, true))
            .done(_.bind(this.render_matrix, this))
            .fail(_.bind(function (xhr) {
                this.$('.report').empty().append(alert_for_xhr(xhr));
            }, this));
    },
    render_matrix: function (matrix) {
        this.$job_ids.val(matrix.job_ids.join('\n'));
        this.$('.report').html(this.report_template(report_data(matrix)));
    },
});

})();


// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.Jobs = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var link = function (path, text) {
    return $('<a/>').attr('href', beaker_url_prefix + path).text(text);
};

var JobIdCell = Backgrid.Cell.extend({
    className: 'job-id-cell',
    render: function () {
        this.$el.empty().append(link('jobs/' + this.model.get('id'), this.model.get('t_id')));
        return this;
    },
});

var WhiteboardCell = BackgridTruncatedMarkdownCell.extend({
    render: function () {
        BackgridTruncatedMarkdownCell.prototype.render.apply(this, arguments);
        if (!this.el.hasChildNodes())
            this.$el.text(this.model.get('whiteboard') || '');
        return this;
    },
});

var GroupCell = Backgrid.StringCell.extend({
    className: 'group-cell',
    render: function () {
        var group = this.model.get('group');
        this.$el.empty().append(group && link('groups/' + encodeURIComponent(group), group));
        return this;
    },
});

var OwnerCell = Backgrid.StringCell.extend({
    className: 'owner-cell',
    render: function () {
        this.$el.empty().append($('<a/>')
            .attr('href', 'mailto:' + this.model.get('owner_email'))
            .text(this.model.get('owner')));
        return this;
    },
});

var ActionCell = Backgrid.Cell.extend({
    className: 'action-cell',
    events: {
        'click .delete': 'delete_job',
    },
    render: function () {
        var id = this.model.get('id');
        var button = function (text, class_name) {
            return $('<a href="#" class="btn"/>').addClass(class_name).attr('data-job-id', id).text(text);
        };
        this.$el.empty().append($('<div class="job-action-container btn-group"/>').append(
            link('jobs/clone?job_id=' + id, 'Clone').addClass('btn'),
            this.model.get('can_cancel') && button('Cancel', 'cancel-job'),
            this.model.get('can_delete') && button('Delete', 'delete'),
            link('to_xml?taskid=' + this.model.get('t_id'), 'Export').addClass('btn')));
        return this;
    },
    delete_job: function (evt) {
        evt.preventDefault();
        var model = this.model;
        confirm_job_delete(model.get('id'))
            .done(function () { model.collection.remove(model); });
    },
});

window.JobsView = StatusSearchGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'jobs';
        options.columns = [
            {name: 'id', label: 'ID', cell: JobIdCell, editable: false},
            {name: 'whiteboard', label: 'Whiteboard', cell: WhiteboardCell, editable: false},
            {name: 'group', label: 'Group', cell: GroupCell, editable: false},
            {name: 'owner', label: 'Owner', cell: OwnerCell, editable: false},
            {name: 'task_counts', label: 'Progress', cell: BackgridProgressCell, editable: false, sortable: false},
            {name: 'status', label: 'Status', cell: BackgridJobStatusCell, editable: false},
            {name: 'result', label: 'Result', cell: BackgridResultCell, editable: false},
            {name: 'action', label: 'Action', cell: ActionCell, editable: false, sortable: false},
        ];
        options.query_builder_columns = [
            {name: 'id', label: 'ID', cell: Backgrid.NumberCell},
            {name: 'whiteboard', label: 'Whiteboard'},
            {name: 'group', label: 'Group'},
            {name: 'owner', label: 'Owner'},
            {name: 'owner_email', label: 'Owner Email'},
            {name: 'product', label: 'Product'},
            {name: 'retention_tag', label: 'Retention Tag'},
            {name: 'status', label: 'Status'},
            {name: 'result', label: 'Result'},
        ];
        StatusSearchGrid.prototype.initialize.apply(this, arguments);
    },
});

})();

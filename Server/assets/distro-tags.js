// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2 of the License, or
// (at your option) any later version.

;(function () {

window.DistroTags = BeakerPageableCollection.extend({
    initialize: function (attributes, options) {
        this.url = options.url;
    },
});

var DistroTagCell = Backgrid.StringCell.extend({
    className: 'distro-tag-cell',
    render: function () {
        var tag = this.model.get('tag');
        var search = $.param({
            'distrosearch-0.table': 'Tag',
            'distrosearch-0.operation': 'is',
            'distrosearch-0.value': tag,
        });
        this.$el.empty().append($('<a/>')
            .attr('href', beaker_url_prefix + 'distros/?' + search)
            .text(tag));
        return this;
    },
});

window.DistroTagsView = BeakerGrid.extend({
    initialize: function (options) {
        options.collection = this.model;
        options.name = 'distro-tags';
        options.columns = [
            {name: 'tag', label: 'Tag', cell: DistroTagCell, editable: false},
        ];
        options.query_builder_columns = options.columns;
        BeakerGrid.prototype.initialize.apply(this, arguments);
    },
});

})();

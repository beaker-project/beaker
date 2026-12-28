<div xmlns="http://www.w3.org/1999/xhtml"
 xmlns:py="http://purl.org/kid/ns#"
 class="job-action-container btn-group">
  <a class="btn" href="${value.clone_link()}">Clone</a>
  <a py:if="value.can_cancel(tg.identity.user) and not value.is_finished()"
     class="btn cancel-job" href="#" data-job-id="${value.id}">Cancel</a>
  <a py:if="value.can_delete(tg.identity.user) and value.is_finished()"
     class="btn delete-job" href="#" data-job-id="${value.id}">Delete</a>
  <a class="btn" href="${export}">Export</a>
</div>

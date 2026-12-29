<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:py="http://purl.org/kid/ns#"
    py:extends="'master.kid'">

<head>
    <meta content="text/html; charset=UTF-8" http-equiv="content-type" py:replace="''"/>
    <title>Job ${job.t_id} - ${job.whiteboard} | ${job.status} | ${job.result}</title>
</head>
<body class="with-localised-datetimes">
 <a data-toggle="collapse" href="#job_history">Toggle Job history</a>
 <div style='padding-bottom:0.25em' id="job_history" class="collapse">
  <table id="job_history_datagrid" class="table table-striped table-hover table-one-line-per-row">
   <thead>
    <tr>
     <th>User</th>
     <th>Via</th>
     <th>Created</th>
     <th>Object</th>
     <th>Field Name</th>
     <th>Action</th>
     <th>Old value</th>
     <th>New value</th>
    </tr>
   </thead>
   <tbody>
    <tr py:for="entry in job.all_activity">
     <td>${entry.user}</td>
     <td>${entry.service}</td>
     <td>${entry.created}</td>
     <td>${entry.object_name()}</td>
     <td>${entry.field_name}</td>
     <td>${entry.action}</td>
     <td>${entry.old_value}</td>
     <td>${entry.new_value}</td>
    </tr>
   </tbody>
  </table>
 </div>
 <table class="table job">
 <tbody>
  <tr>
   <th>Job ID</th>
   <td>
    <a href="${tg.url('/jobs/%s' % job.id)}">${job.t_id}</a>
   </td>
   <th>Group</th>
   <td style="min-width: 100px;">
    <a py:if="job.group"
     href="${tg.url('/groups/edit?group_id=%d' % job.group.group_id)}">
     ${job.group}
    </a>
   </td>
   <th>Status</th>
   <td>
    <span py:if="job.is_dirty" class="statusDirty">Updating…</span>
    <span py:if="not job.is_dirty" class="status${job.status}">${job.status}</span>
   </td>
   <th>Result</th>
   <td class="result${job.result}">${job.result}</td>
  </tr>
  <tr>
   <th>Owner</th>
   <td>${job.owner.email_link}</td>
   <th>CC</th>
   <td>${'; '.join(job.cc)}</td>
   <th>Progress</th>
   <td>${job.progress_bar}</td>
   <th rowspan="2">Action(s)</th>
   <td rowspan="2">
    <div class="job-action-container btn-group">
     <a class="btn" href="${job.clone_link()}">Clone</a>
     <a py:if="job.can_cancel(tg.identity.user) and not job.is_finished()"
        class="btn cancel-job" href="#" data-job-id="${job.id}">Cancel</a>
     <a py:if="job.can_delete(tg.identity.user) and job.is_finished()"
        class="btn delete-job" href="#" data-job-id="${job.id}">Delete</a>
     <a class="btn" href="${tg.url('/to_xml?taskid=%s' % job.t_id)}">Export</a>
    </div>
   </td>
  </tr>
  <tr>
  <th>Retention Tag</th>
  <td>
   <select id="job_retentiontag" disabled="${not job.can_change_retention_tag(tg.identity.user) and 'disabled' or None}">
    <option py:for="tag in retention_tags" value="${tag.tag}"
            data-needs-product="${tag.requires_product() and 'true' or 'false'}"
            selected="${tag == job.retention_tag and 'selected' or None}">${tag.tag}</option>
   </select>
  </td>
  <th>Product</th>
  <td colspan="3">
   <select id="job_product" class="input-block-level" disabled="${not job.can_change_product(tg.identity.user) and 'disabled' or None}">
    <option value="">No Product</option>
    <option py:for="product in products" value="${product.name}"
            selected="${product == job.product and 'selected' or None}">${product.name}</option>
   </select>
  </td>
  </tr>
  <tr>
   <th>Whiteboard</th>
   <td colspan="7">
    <form py:if="job.can_change_whiteboard(tg.identity.user)" id="job_whiteboard_form" style="display: none;">
     <input type="text" name="whiteboard" value="${job.whiteboard}" style="width: 20em;"/>
     <button type="submit">Save</button>
    </form>
    <span>${job.whiteboard} <a py:if="job.can_change_whiteboard(tg.identity.user)" class="edit-whiteboard" href="#">(Edit)</a></span>
   </td>
  </tr>
  <tr py:if="job.can_change_priority(tg.identity.user) and job.is_queued()">
   <td class="title">Set all RecipeSet priorities</td>
   <td colspan="3">
    <a py:for="priority in priorities" class="set-all-priorities" href="#" data-priority="${priority.value}">${priority.value} </a>
   </td>
  </tr>
 </tbody>
 </table>
  <div py:for="recipeset in job.recipesets" class="recipeset">
    <?python
        allowed_priorities = recipeset.allowed_priorities(tg.identity.user)
    ?>
   <table style="width: 100%;" id="RS_${recipeset.id}">
    <tr>
     <td class="title"><b>RecipeSet ID</b></td>
     <td class="value">${recipeset.t_id}</td>
     <td style="min-width: 30em">
      <span id="response_${recipeset.id}" class="form-inline" py:if="recipeset.can_waive(tg.identity.user)">
       <div class="ackpanel" py:if="recipeset.is_finished()" data-recipeset-id="${recipeset.id}">
        <label class="radio">
         <input type="radio" name="response_box_${recipeset.id}" value="ack" checked="${not recipeset.waived and 'checked' or None}"/> Ack
        </label>
        <label class="radio">
         <input type="radio" name="response_box_${recipeset.id}" value="nak" checked="${recipeset.waived and 'checked' or None}"/> Nak
        </label>
       </div>
      </span>
     </td>
     <td class="title" py:if="recipeset.is_queued() and allowed_priorities"><b>Priority</b></td>
     <td class="value" py:if="recipeset.is_queued() and allowed_priorities">
      <select id="priority_recipeset_${recipeset.id}" class="recipeset-priority" data-recipeset-id="${recipeset.id}">
       <option py:for="priority in allowed_priorities" value="${priority.value}"
               selected="${priority == recipeset.priority and 'selected' or None}">${priority.value}</option>
      </select>
     </td>
     <td class="title"><b>Action</b></td>
     <td class="value">
      <div class="btn-group">
       <a class="btn" href="${recipeset.clone_link()}">Clone</a>
       <a py:if="recipeset.can_cancel(tg.identity.user) and not recipeset.is_finished()"
          class="btn cancel-recipeset" href="#" data-recipeset-id="${recipeset.id}">Cancel</a>
      </div>
     </td>
    </tr>
   </table>
   <div py:for="recipe in recipeset.recipes" py:strip="True" py:if="hasattr(recipe, 'guests')">
    <div py:content="recipe_widget(recipe=recipe)" class="recipe">Recipe goes here</div>
    <div py:for="guest in recipe.guests" class="recipe guest-recipe" py:content="recipe_widget(recipe=guest)">Guest goes here</div>
   </div>
  </div>
  <script type="text/javascript">
  $(function () {
      new JobAttributesView({el: 'body', model: new Job({id: ${job.id}})});
  });
  </script>
</body>
</html>

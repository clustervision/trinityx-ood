var currentLocation = window.location;
var currentUrl = currentLocation.protocol + "//" + currentLocation.host + currentLocation.pathname;
if (currentUrl[currentUrl.length - 1] != '/') {
    currentUrl += '/';
}
function renderNewUserButton(cell, formatterParams) {
    return "<button class='btn btn-primary' onclick='handle_new_button(\"users\")'>Add new user</button>"
}
function renderUpdateUserButton(cell, formatterParams) {
    return "<button class='btn btn-primary' onclick='handleUpdateButton(\"users\", \"" + cell.getData().uid + "\")'>Edit</button>"
}
function renderDeleteUserButton(cell, formatterParams) {
    return "<button class='btn btn-danger' onclick='handleDeleteButton(\"users\", \"" + cell.getData().uid + "\")'>Delete</button>"
}
function renderUserButtons(cell, formatterParams) {
    return renderUpdateUserButton(cell, formatterParams) + " " + renderDeleteUserButton(cell, formatterParams)
}
function renderRole(cell, formatterParams) {
    // the role trixd applies; the role stored for the user, given on the Roles tab, when it is lower
    var user = cell.getData();
    var shown = $('<span>').text(user.effective || user.role || '');
    var note = '';
    if (!user.effective) {
        note = '(stored; this trixd does not say which role it applies)';
    } else if (user.role && user.role !== user.effective) {
        note = '(own: ' + user.role + (user.effective === trixdRoles[0] ? ', not applied: disabled)' : ', the rest by group)');
    }
    if (note) {
        shown.append(' ').append($('<span class="text-muted">').text(note));
    }
    return shown.html();
}
function renderGroups(cell, formatterParams) {
    // the user's own group says nothing here; the edit dialog lists them all
    var own = cell.getData().uid;
    var groups = (cell.getValue() || []).filter(function (group) { return group != own; });
    if (!groups.length) {
        return "<span class='text-muted'>-</span>";
    }
    var shown = $('<span>').text(groups[0]);
    if (groups.length > 1) {
        shown.append(' ').append($("<span class='badge badge-light border'>").attr('title', groups.join(', ')).text('+'));
    }
    return shown.html();
}

function renderNewGroupButton(cell, formatterParams) {
    return "<button class='btn btn-primary' onclick='handle_new_button(\"groups\")'>Add new Group</button>"
}
function renderUpdateGroupButton(cell, formatterParams) {
    return "<button class='btn btn-primary' onclick='handleUpdateButton(\"groups\", \"" + cell.getData().cn + "\")'>Edit</button>"
}
function renderDeleteGroupButton(cell, formatterParams) {
    return "<button class='btn btn-danger' onclick='handleDeleteButton(\"groups\", \"" + cell.getData().cn + "\")'>Delete</button>"
}
function renderGroupButtons(cell, formatterParams) {
    return renderUpdateGroupButton(cell, formatterParams) + " " + renderDeleteGroupButton(cell, formatterParams)
}

function renderNewUsergroupButton(cell, formatterParams) {
    return "<button class='btn btn-primary' onclick='loadUsergroupModal(\"create\", null)'>Add new usergroup</button>"
}
function renderUsergroupButtons(cell, formatterParams) {
    var name = cell.getData().name;
    return "<button class='btn btn-primary' onclick='loadUsergroupModal(\"update\", \"" + name + "\")'>Edit</button> " +
        "<button class='btn btn-danger' onclick='loadUsergroupModal(\"delete\", \"" + name + "\")'>Delete</button>"
}
function renderMembers(cell, formatterParams) {
    var members = cell.getValue() || {};
    return Object.keys(members).sort().map(function (user) { return user + " (" + members[user] + ")" }).join(", ");
}
function renderNewRoleButton(cell, formatterParams) {
    return "<button class='btn btn-primary' onclick='roleDialog(\"create\")'>Assign role</button>"
}
function renderRoleButtons(cell, formatterParams) {
    return "<button class='btn btn-primary' data-mode='update'>Change</button> <button class='btn btn-danger' data-mode='remove'>Remove</button>"
}
function renderRoleKind(cell, formatterParams) {
    return cell.getValue() == 'user' ? 'user' : '<b>Luna</b> directory group';
}
function renderHeldRole(cell, formatterParams) {
    // a role trixd does not have is held in a Luna usergroup only
    if (!cell.getValue()) {
        return "<span class='text-muted'>-</span>";
    }
    var role = $('<span>').text(cell.getValue());
    return (trixdRoles.indexOf(cell.getValue()) < 0 ? '<b>Luna</b> group ' : '') + role.html();
}
function renderModalHeader(target, mode, name) {
    var text;
    if (mode == 'delete') {
        text = "Deleting " + target + " " + name;
    } else if (mode == 'update') {
        text = "Editing " + target + " " + name;
    } else if (mode == 'create') {
        text = "Creating new " + target;
    }
    return text;
}   
function renderModalFooter(target, mode, name) {
    var button;
    if (mode == 'delete') {
        button = '<button type="button" class="btn btn-danger" onclick="handleDeleteSubmitButton(\'' + target + '\', \'' + name + '\')">Delete</button>';
    } else {
        button = '<button type="button" class="btn btn-primary" onclick="handleSubmitButton(\'' + target + '\', \'' + name + '\', \'' + mode + '\')">Submit</button>';
    }
    return button;
}
function renderModalBody(target, mode, name, data) {
    return data;
}

function loadModal(target, mode, name) {
    var endpointUrl = (name == null) ? currentUrl + 'modal/' + target + '/' + mode : currentUrl + 'modal/' + target + '/' + mode +  '/' + name ;

    $.ajax({
        url: endpointUrl,
        type: 'GET',
        success: function (data) {
            var modalHeader = renderModalHeader(target, mode, name);
            var modalFooter = renderModalFooter(target, mode, name);
            var modalBody = renderModalBody(target, mode, name, data);
            displayModal(modalHeader, modalBody, modalFooter);

            console.log("Displaying modal for " + target + " " + mode + " " + name);
            console.log("Endpoint URL: " + endpointUrl);
            console.log("Modal Header: " + modalHeader);
            console.log("Modal Footer: " + modalFooter);
        },
        error: function (request) {
            message = JSON.parse(request.responseText).message
            displayAlert('danger', "Error while loading modal: " + message);
            refreshTables();
        }
    });
}

// What each tab reloads. A change to a user can change the groups table and the other
// way round (member lists, personal groups), so those two reload together.
var tabTables = {
    users: ['users', 'groups'],
    groups: ['users', 'groups'],
    usergroups: ['usergroups'],
    roles: ['roles'],
};
function refreshTables(tab) {
    tab = tab || $('#myTab a.nav-link.active').attr('aria-controls') || 'users';
    tabTables[tab].forEach(function (name) {
        tables[name].setData(currentUrl + name);
    });
}

// ── Luna's rights, through trixd ─────────────────────────────────────

function loadLunaModal(endpointUrl, modalHeader, modalFooter) {
    $.ajax({
        url: endpointUrl,
        type: 'GET',
        success: function (data) {
            displayModal(modalHeader, data, modalFooter);
        },
        error: function (request) {
            message = JSON.parse(request.responseText).message
            displayAlert('danger', "Error while loading modal: " + message);
            refreshTables();
        }
    });
}

function postLunaAction(url, formdata) {
    $.ajax({
        url: url,
        type: 'POST',
        data: JSON.stringify(formdata),
        success: function (data) {
            $('#modal').modal('hide');
            refreshTables();
            displayAlert('success', data.message);
        },
        error: function (request) {
            // closed, so the reason on the page behind it is seen
            $('#modal').modal('hide');
            message = JSON.parse(request.responseText).message
            displayAlert('danger', message);
            // the tables show what a change that stopped halfway did, or that the name is gone
            refreshTables();
        }
    });
}

function loadUsergroupModal(mode, name) {
    var url = currentUrl + 'luna/modal/usergroups/' + mode + (name == null ? '' : '/' + name);
    var header, footer;
    if (mode == 'delete') {
        header = "Deleting usergroup " + name;
        footer = '<button type="button" class="btn btn-danger" onclick="postLunaAction(currentUrl + \'luna/action/usergroups/' + name + '/_delete\', {})">Delete</button>';
    } else {
        header = (mode == 'create') ? "Creating new usergroup" : "Editing usergroup " + name;
        footer = '<button type="button" class="btn btn-primary" onclick="handleUsergroupSubmit(\'' + mode + '\', \'' + name + '\')">Submit</button>';
    }
    loadLunaModal(url, header, footer);
}

function handleUsergroupSubmit(mode, name) {
    var formdata = {
        'name': $('#usergroup-name').val(),
        'comment': $('#usergroup-comment').val(),
        'hardware': $('#usergroup-hardware').is(':checked')
    };
    var url = (mode == 'create') ? currentUrl + 'luna/action/usergroups/_create'
                                 : currentUrl + 'luna/action/usergroups/' + name + '/_update';
    postLunaAction(url, formdata);
}

function roleDialog(mode, row) {
    if (mode == 'remove') {
        var asked = $('<span>').text('Remove ' + (row.role ? 'the role ' + row.role : 'the Luna administrator rights') + ' of ' + row.name + (row.usergroup ? ' in usergroup ' + row.usergroup : '') + '?');
        displayModal('Removing a role', asked.html(), '<button type="button" class="btn btn-danger" id="role-remove">Remove</button>');
        $('#role-remove').on('click', function () { postLunaAction(currentUrl + 'roles/action/_remove', row); });
        return;
    }
    loadLunaModal(currentUrl + 'roles/modal?' + $.param(row || {}), row ? 'Changing the role of ' + row.name : 'Assigning a role',
        '<button type="button" class="btn btn-primary" onclick="handleRoleSubmit()">' + (row ? 'Change' : 'Assign') + '</button>');
}

function chosenRole() {
    var kind = $('#modal-form input[name="role-kind"]:checked').val();
    var chosen = {
        'kind': kind,
        'name': $('#modal-form [data-kind="' + kind + '"] .role-name').val(),
        'role': $('#role-role').val(),
        'usergroup': $('#role-usergroup').val(),
        'was': $('#modal-form').attr('data-was'),
        'source': $('#modal-form').attr('data-source')
    };
    // Luna's administrator rights are sent only when the box was changed, so giving a role asks nothing about them
    var box = $('#role-administrator')[0];
    if (box && box.checked != box.defaultChecked) {
        chosen.administrator = box.checked;
    }
    return chosen;
}

function describeRole() {
    // what a submit would write, for the kind, name, role and usergroup as they are now
    var chosen = chosenRole();
    $('#modal-form [data-kind]').each(function () { $(this).toggle($(this).attr('data-kind') == chosen.kind); });
    $('#modal-form .says-name').text(chosen.name);
    $('#modal-form .says-role').text(chosen.role);
    $('#modal-form .says-usergroup').text(chosen.usergroup || '');
    var lunaOnly = !chosen.role || $('#role-role option:selected').is('[data-luna]');
    $('#modal-form .role-in-trixd').toggle(!lunaOnly);
    $('#modal-form .role-in-luna-only').toggle(lunaOnly);
    $('#modal-form .role-given').toggle(!!chosen.role);
    $('#modal-form .role-administrator').toggle('administrator' in chosen);
}

function handleRoleSubmit() {
    postLunaAction(currentUrl + 'roles/action/_assign', chosenRole());
}

function listNotLoaded(target) {
    return function (error) {
        error.text().then(errorMessage => {
            if (error.status != 403) {
                displayAlert('danger', "Data load error " + error.status + ": " + error.statusText + " - " + errorMessage);
                return;
            }
            // refused: no tab rather than an empty one; with no tab left, the first refusal's own reason
            var tab = $('#' + target + '-tab');
            tab.parent().hide();
            $('#' + target).removeClass('show active');
            if (!$('#refused').text()) {
                $('#refused').text(JSON.parse(errorMessage).message);
            }
            var left = $('#myTab a.nav-link:visible');
            $('#refused').toggleClass('d-none', left.length > 0);
            $('#myTab').toggle(left.length > 0);
            if (tab.hasClass('active')) {
                left.first().tab('show');
            }
        });
    };
}

function handle_new_button(target) {
    loadModal(target, 'create', null);
}
function handleUpdateButton(target, name) {
    loadModal(target, 'update', name);
}
function handleDeleteButton(target, name) {
    loadModal(target, 'delete', name);
}
function handleDeleteSubmitButton(target, name) {
    $.ajax({
        url: currentUrl + 'action/' + target + '/' + name + '/_delete',
        type: 'POST',
        success: function (data) {
            $('#modal').modal('hide');
            refreshTables();
            // deleted, but something is left to do: the message says what
            displayAlert(data.warning ? 'warning' : 'success', data.message);
        },
        error: function (request) {
            $('#modal').modal('hide');
            message = JSON.parse(request.responseText).message
            displayAlert('danger', message);
            refreshTables();
        }
    });
}
function handleSubmitButton(target, name, mode) {
    var url;
    var formdata = {};

    $("#modal-form input.form-entry").map(function () { formdata[$(this).attr('id')] = $(this).val() })
    if (target == 'groups') {
        formdata['member'] = [];
        $('#modal-form select.form-entry option:selected').each(function () {
            formdata['member'].push($(this).val());
        })
    }

    if (target == 'users') {
        formdata['memberOf'] = [];
        $('#modal-form select.form-entry option:selected').each(function () {
            formdata['memberOf'].push($(this).val());
        })
    }

    if (mode == 'update') {
        url = currentUrl + 'action/' + target + '/' + name + '/_update';
    } else if (mode == 'create') {
        url = currentUrl + 'action/' + target + '/_create';
    }

    $.ajax({
        url: url,
        type: 'POST',
        data: JSON.stringify(formdata),
        success: function (data) {
            $('#modal').modal('hide');
            refreshTables();
            // made, but something is left to do: the message says what
            displayAlert(data.warning ? 'warning' : 'success', data.message);
        },
        error: function (request) {
            $('#modal').modal('hide');
            message = JSON.parse(request.responseText).message
            displayAlert('danger', message);
            // the tables show what a change that stopped halfway did, or that the name is gone
            refreshTables();
        }
    });
    return false;
}




var tables = {}
window.onload = function () {

    tables['users'] = new Tabulator("#users-table", {
        ajaxURL: currentUrl + '/users',
        columns: [
            { formatter:"responsiveCollapse", width:"10%", hozAlign:"center", headerSort:false},
            { title: "Name", field: "uid", sorter:"string", width:"20%", responsive: 0},
            { title: "UID", field: "uidNumber", sorter: "string",width:"10%", responsive: 0},
            { title: "Groups", field: "memberOf", formatter: renderGroups, headerSort: false, width:"20%", responsive: 0},
            { title: "Role", field: "effective", sorter: "string", formatter: renderRole, width:"20%", responsive: 0},
            { title: "Actions", field: "actions", formatter: "html", width: 200, align: "center",width:"20%", responsive: 0, formatter: renderUserButtons },
            { title: "GID", field: "gidNumber", sorter: "string", responsive: 1},
            { title: "Home", field: "homeDirectory", sorter: "string", responsive: 1},
            { title: "Shell", field: "loginShell", sorter: "string", responsive: 1},
            { title: "Password", field: "passwordState", sorter: "string", responsive: 1},
            { title: "Common Name", field: "cn", sorter: "string", responsive: 1},
            { title: "Given Name", field: "givenName", sorter: "string", responsive: 1},
            { title: "Surname", field: "sn", sorter: "string", responsive: 1},
            { title: "Email", field: "mail", sorter: "string", responsive: 1},
            { title: "Phone", field: "telephoneNumber", sorter: "string", responsive: 1},
            { title: "Expire", field: "shadowExpire", sorter: "string", responsive: 1},
            { title: "Last Change", field: "shadowLastChange", sorter: "string", responsive: 1},
        ],
        layout: "fitData",
        responsiveLayout:"collapse",
        pagination: "local",
        paginationSize: 10,
        paginationSizeSelector: [10, 20, 50, 100],
        initialSort: [
            { column: "uid", dir: "asc" },
        ],
        responsiveLayoutCollapseStartOpen:false,
    });

    tables['groups'] = new Tabulator("#groups-table", {
        ajaxURL: currentUrl + '/groups',
        columns: [
            { formatter:"responsiveCollapse", width:"10%", hozAlign:"center", headerSort:false},
            { title: "Name", field: "cn", sorter:"string", width:"40%", responsive: 0},
            { title: "GID", field: "gidNumber", sorter: "string",width:"10%", responsive: 0},
            { title: "Actions", field: "actions", formatter: "html", width: 200, align: "center",width:"40%", responsive: 0, formatter: renderGroupButtons },
            { title: "Users", field: "member", sorter: "string", responsive: 1}
        ],
        layout: "fitData",
        responsiveLayout:"collapse",
        pagination: "local",
        paginationSize: 10,
        paginationSizeSelector: [10, 20, 50, 100],
        initialSort: [
            { column: "cn", dir: "asc" },
        ],
        responsiveLayoutCollapseStartOpen:false,
    });


    tables['users'].on("dataLoadError", listNotLoaded('users'));
    tables['groups'].on("dataLoadError", listNotLoaded('groups'));

    // loaded with the page, as every list is: a tab Luna refuses is hidden before it is opened
    tables['usergroups'] = new Tabulator("#usergroups-table", {
        ajaxURL: currentUrl + 'usergroups',
        columns: [
            { formatter:"responsiveCollapse", width:"10%", hozAlign:"center", headerSort:false},
            { title: "Name", field: "name", sorter:"string", width:"20%", responsive: 0},
            { title: "<b>Luna</b> hardware", field: "hardware", formatter: "tickCross", formatterParams: {allowEmpty: true}, width:"15%", responsive: 0},
            { title: "Members and roles", field: "members", formatter: renderMembers, headerSort: false, width:"30%", responsive: 0},
            { title: "Actions", field: "actions", formatter: renderUsergroupButtons, width:"25%", responsive: 0},
            { title: "Comment", field: "comment", sorter: "string", responsive: 1},
        ],
        layout: "fitData",
        responsiveLayout:"collapse",
        pagination: "local",
        paginationSize: 10,
        paginationSizeSelector: [10, 20, 50, 100],
        initialSort: [
            { column: "name", dir: "asc" },
        ],
        responsiveLayoutCollapseStartOpen:false,
    });

    tables['usergroups'].on("dataLoadError", listNotLoaded('usergroups'));
    $("#new-usergroup-wrapper").html(renderNewUsergroupButton());

    tables['roles'] = new Tabulator("#roles-table", {
        ajaxURL: currentUrl + 'roles',
        ajaxResponse: function (url, params, response) {
            // what a daemon refused is not in the rows, and is not listed either
            $('#roles-refused').text(response.refused.length ? 'Shown: what trixd and Luna let you manage. Others are not listed.' : '');
            return response.rows;
        },
        columns: [
            { title: "Name", field: "name", sorter:"string", width:"20%"},
            { title: "User or group", field: "kind", formatter: renderRoleKind, width:"17%"},
            { title: "Role", field: "role", formatter: renderHeldRole, width:"13%"},
            { title: "Luna usergroup", field: "usergroup", sorter:"string", width:"15%"},
            { title: "<b>Luna</b> administrator", field: "administrator", formatter: function (cell) { return cell.getValue() ? 'yes' : ''; }, width:"17%"},
            { title: "Actions", formatter: renderRoleButtons, headerSort: false, width:"18%",
              cellClick: function (event, cell) {
                  var mode = $(event.target).attr('data-mode');
                  if (mode) {
                      roleDialog(mode, cell.getData());
                  }
              } },
        ],
        layout: "fitData",
        pagination: "local",
        paginationSize: 10,
        paginationSizeSelector: [10, 20, 50, 100],
        initialSort: [
            { column: "name", dir: "asc" },
        ],
    });
    tables['roles'].on("dataLoadError", listNotLoaded('roles'));
    $("#new-role-wrapper").html(renderNewRoleButton());
    // the role form says what it would write, as it opens and as it is filled in
    $('#modal').on('show.bs.modal', describeRole);
    $(document).on('change input', '.role-form', describeRole);

    $("#new-user-wrapper").html(renderNewUserButton());
    $("#new-group-wrapper").html(renderNewGroupButton());

    // reload on tab switch so changes made from the other tab (or outside
    // the app) show up without a full page refresh
    $('a[data-toggle="tab"]').on('shown.bs.tab', function (event) {
        refreshTables($(event.target).attr('aria-controls'));
    });

    // plain click toggles an entry in the member/group selectors, instead of
    // the native ctrl-click / drag multi-select
    $(document).on('mousedown', '#modal-form select.form-entry[multiple] option', function (e) {
        e.preventDefault();
        this.selected = !this.selected;
        return false;
    });
}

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
function renderUserHoldsButton(cell, formatterParams) {
    return "<button class='btn btn-secondary' onclick='handleHoldsButton(\"users\", \"" + cell.getData().uid + "\")'>Luna rights</button>"
}
function renderUserButtons(cell, formatterParams) {
    return renderUpdateUserButton(cell, formatterParams) + " " + renderDeleteUserButton(cell, formatterParams) +
        " " + renderUserHoldsButton(cell, formatterParams);
}
function renderRole(cell, formatterParams) {
    // the role trixd applies; the role stored for the user, which the form changes, when it is lower
    var user = cell.getData();
    var shown = $('<span>').text(user.effective || user.role || '');
    var note = '';
    if (!user.effective) {
        note = '(stored; this trixd does not say which role it applies)';
    } else if (user.role && user.role !== user.effective) {
        note = '(own: ' + user.role + (user.effective === 'none' ? ', not applied: disabled)' : ', the rest by group)');
    }
    if (note) {
        shown.append(' ').append($('<span class="text-muted">').text(note));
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
        "<button class='btn btn-danger' onclick='loadUsergroupModal(\"delete\", \"" + name + "\")'>Delete</button> " +
        "<button class='btn btn-secondary' onclick='handleHoldsButton(\"usergroups\", \"" + name + "\")'>Holds</button>"
}
function renderMembers(cell, formatterParams) {
    var members = cell.getValue() || {};
    return Object.keys(members).sort().map(function (user) { return user + " (" + members[user] + ")" }).join(", ");
}
function renderAccessButtons(cell, formatterParams) {
    var data = cell.getData();
    return "<button class='btn btn-primary' onclick='loadAccessModal(\"" + data.kind + "\", \"" + data.name + "\")'>Edit</button>"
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
// way round (member lists, personal groups), so those two reload together. The access
// tab loads one kind and one page at a time, so a large cluster is never read whole.
var tabTables = {
    users: ['users', 'groups'],
    groups: ['users', 'groups'],
    usergroups: ['usergroups'],
    access: ['access'],
};
function tableUrl(name) {
    return (name == 'access') ? currentUrl + 'access/' + $('#access-kind').val() : currentUrl + name;
}
function refreshTables(tab) {
    tab = tab || $('#myTab a.nav-link.active').attr('aria-controls') || 'users';
    tabTables[tab].forEach(function (name) {
        tables[name].setData(tableUrl(name));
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

function addUsergroupMember() {
    var user = $('#new-member').val();
    if (!user) {
        return;
    }
    var role = $('#new-member-role').val();
    var select = $('#new-member-role').clone().removeAttr('id').addClass('member-role').val(role);
    var row = $('<tr>').attr('data-user', user)
        .append($('<td>').text(user))
        .append($('<td>').append(select))
        .append($('<td>').html('<button type="button" class="btn btn-sm btn-outline-danger" onclick="removeUsergroupMember(this)">Remove</button>'));
    $('#usergroup-members tbody').append(row);
    $('#new-member option[value="' + user + '"]').remove();
}

function removeUsergroupMember(button) {
    var row = $(button).closest('tr');
    var user = row.attr('data-user');
    $('#new-member').append($('<option>').val(user).text(user));
    row.remove();
}

function handleUsergroupSubmit(mode, name) {
    var members = {};
    $('#usergroup-members tbody tr').each(function () {
        members[$(this).attr('data-user')] = $(this).find('select.member-role').val();
    });
    var formdata = {
        'name': $('#usergroup-name').val(),
        'comment': $('#usergroup-comment').val(),
        'hardware': $('#usergroup-hardware').is(':checked'),
        'members': members
    };
    var url = (mode == 'create') ? currentUrl + 'luna/action/usergroups/_create'
                                 : currentUrl + 'luna/action/usergroups/' + name + '/_update';
    postLunaAction(url, formdata);
}

function loadAccessModal(kind, name) {
    var footer = '<button type="button" class="btn btn-primary" onclick="handleAccessSubmit(\'' + kind + '\', \'' + name + '\')">Submit</button>';
    loadLunaModal(currentUrl + 'luna/modal/access/' + kind + '/' + name, "Access to " + kind + " " + name, footer);
}

function handleAccessSubmit(kind, name) {
    // nine characters, as ls shows them: rwx for owners, usergroups and everyone else
    var mode = '---------'.split('');
    $('#access-mode input.access-bit:checked').each(function () {
        mode[parseInt($(this).attr('data-position'))] = $(this).attr('data-bit');
    });
    var formdata = {
        'owners': $('#access-owners').val() || [],
        'usergroups': $('#access-usergroups').val() || [],
        'access': mode.join('')
    };
    postLunaAction(currentUrl + 'luna/action/access/' + kind + '/' + name + '/_update', formdata);
}

function handleHoldsButton(target, name) {
    var header = (target == 'users') ? "What " + name + " holds in Luna" : "What usergroup " + name + " holds in Luna";
    loadLunaModal(currentUrl + 'luna/modal/holds/' + target + '/' + name, header, '');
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
        formdata['role'] = $('#role-select').val();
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
            { title: "Name", field: "uid", sorter:"string", width:"40%", responsive: 0},
            { title: "UID", field: "uidNumber", sorter: "string",width:"10%", responsive: 0},
            { title: "Actions", field: "actions", formatter: "html", width: 200, align: "center",width:"40%", responsive: 0, formatter: renderUserButtons },
            { title: "GID", field: "gidNumber", sorter: "string", responsive: 1},
            { title: "Home", field: "homeDirectory", sorter: "string", responsive: 1},
            { title: "Shell", field: "loginShell", sorter: "string", responsive: 1},
            { title: "Groups", field: "memberOf", sorter: "string", responsive: 1},
            { title: "Password", field: "passwordState", sorter: "string", responsive: 1},
            { title: "trixd role", field: "effective", sorter: "string", formatter: renderRole, responsive: 1},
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


    tables['users'].on("dataLoadError", function(error){
        error.text().then(errorMessage => {
            displayAlert('danger', "Data load error " + error.status + ": " + error.statusText + " - " + errorMessage);
        });
    });

    tables['groups'].on("dataLoadError", function(error){
        error.text().then(errorMessage => {
            displayAlert('danger', "Data load error " + error.status + ": " + error.statusText + " - " + errorMessage);
        });
    });

    // the Luna tabs: loaded when opened
    tables['usergroups'] = new Tabulator("#usergroups-table", {
        columns: [
            { formatter:"responsiveCollapse", width:"10%", hozAlign:"center", headerSort:false},
            { title: "Name", field: "name", sorter:"string", width:"30%", responsive: 0},
            { title: "Hardware", field: "hardware", formatter: "tickCross", width:"10%", responsive: 0},
            { title: "Actions", field: "actions", formatter: renderUsergroupButtons, width:"50%", responsive: 0},
            { title: "Members", field: "members", formatter: renderMembers, responsive: 1},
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

    // the app hands out a page at a time, sorted by name, and filters the names itself
    tables['access'] = new Tabulator("#access-table", {
        columns: [
            { title: "Kind", field: "kind", headerSort:false},
            { title: "Name", field: "name", headerSort:false, headerFilter: "input"},
            { title: "Owners", field: "owners", headerSort:false},
            { title: "Usergroups", field: "usergroups", headerSort:false},
            { title: "Access", field: "access", headerSort:false},
            { title: "Actions", field: "actions", formatter: renderAccessButtons, headerSort:false},
        ],
        layout: "fitData",
        pagination: true,
        paginationMode: "remote",
        filterMode: "remote",
        paginationSize: 20,
        paginationSizeSelector: [20, 50, 100],
    });

    ['usergroups', 'access'].forEach(function (name) {
        tables[name].on("dataLoadError", function(error){
            error.text().then(errorMessage => {
                displayAlert('danger', "Data load error " + error.status + ": " + error.statusText + " - " + errorMessage);
            });
        });
    });
    $("#new-usergroup-wrapper").html(renderNewUsergroupButton());
    $('#access-kind').on('change', function () { refreshTables('access'); });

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

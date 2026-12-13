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

function refreshTables() {
    // deleting or editing a user can change the groups table and vice versa
    // (member lists, auto-removed personal groups), so always reload both
    tables['users'].setData(currentUrl + 'users');
    tables['groups'].setData(currentUrl + 'groups');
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
            displayAlert('success', data.message);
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
            displayAlert('success', data.message);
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
            { title: "Name", field: "uid", sorter:"string", width:"20%", responsive: 0},
            { title: "UID", field: "uidNumber", sorter: "string",width:"10%", responsive: 0},
            { title: "Groups", field: "memberOf", formatter: renderGroups, headerSort: false, width:"20%", responsive: 0},
            { title: "Actions", field: "actions", formatter: "html", width: 200, align: "center",width:"40%", responsive: 0, formatter: renderUserButtons },
            { title: "GID", field: "gidNumber", sorter: "string", responsive: 1},
            { title: "Home", field: "homeDirectory", sorter: "string", responsive: 1},
            { title: "Shell", field: "loginShell", sorter: "string", responsive: 1},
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


    tables['users'].on("dataLoadError", listNotLoaded('users'));
    tables['groups'].on("dataLoadError", listNotLoaded('groups'));

    $("#new-user-wrapper").html(renderNewUserButton());
    $("#new-group-wrapper").html(renderNewGroupButton());

    // reload on tab switch so changes made from the other tab (or outside
    // the app) show up without a full page refresh
    $('a[data-toggle="tab"]').on('shown.bs.tab', refreshTables);

    // plain click toggles an entry in the member/group selectors, instead of
    // the native ctrl-click / drag multi-select
    $(document).on('mousedown', '#modal-form select.form-entry[multiple] option', function (e) {
        e.preventDefault();
        this.selected = !this.selected;
        return false;
    });
}

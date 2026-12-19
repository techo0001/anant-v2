// /desk/anant: sends each person to the home screen of their highest permission.
frappe.pages["anant"].on_page_load = function () {
	anant.go_home();
};
frappe.pages["anant"].on_page_show = function () {
	anant.go_home();
};

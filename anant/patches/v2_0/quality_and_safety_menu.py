"""Quality Plans move from Anant's menu to the Quality one, which is now called Quality and Safety,
and the site's own Safety Goal, Procedure and Feedback leave it (their records are kept)."""

from anant.services import quality_menu


def execute():
	quality_menu.arrange()

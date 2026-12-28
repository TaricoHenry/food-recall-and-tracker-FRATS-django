class RuleError(Exception):
    """A business rule refused the action. The message is shown to the user as written."""

    def __init__(self, message, field=None, **data):
        super().__init__(message)
        self.message = message
        self.field = field
        self.data = data


class AlreadyRecorded(Exception):
    """The same form was submitted twice; the first submission stands."""

    def __init__(self, url):
        super().__init__("already recorded")
        self.url = url

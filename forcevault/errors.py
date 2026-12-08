class Damaged(IOError):
    def __init__(self, key, version):
        self.key, self.version = key, version
        super().__init__(f'no readable sample for {key!r} at version {version}')


class InterruptedWrite(IOError):
    pass

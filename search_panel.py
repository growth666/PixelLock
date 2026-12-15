"""Local image search workspace."""
from pathlib import Path
from time import perf_counter
import traceback

from PySide6.QtCore import Qt, QThread, QSignalBlocker
from PySide6.QtGui import QPixmap, QImageReader
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QFrame, QFileDialog, QDoubleSpinBox, QListWidget, QListWidgetItem,
    QProgressBar,
)

from pixel_theme import PixelComboBox, PixelSpinBox, pixel_icon
from retrieval import Gallery, Index, EXTENSIONS


class Job(QThread):
    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.error = ''

    def run(self):
        start = perf_counter()
        try:
            self.value = self.operation()
        except Exception:
            self.error = traceback.format_exc()
        self.elapsed = (perf_counter() - start) * 1000


def label(style='muted'):
    w = QLabel()
    w.setObjectName(style)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def preview(path):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        reader.setScaledSize(size.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio))
    return QPixmap.fromImage(reader.read())


class SearchPanel(QWidget):
    def __init__(self, root):
        super().__init__()
        self.folder = root / 'gallery'
        self.index = self.query = self.report = self.job = None
        self.elapsed = 0
        self.message = ('请选择图库', 'Choose a gallery')
        self.bindings = []
        self.en = False
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 12, 0, 0)
        page.setSpacing(14)
        body = QHBoxLayout()
        body.setSpacing(16)
        page.addLayout(body, 1)
        self.controls = QFrame()
        self.controls.setObjectName('panel')
        self.controls.setFixedWidth(284)
        body.addWidget(self.controls)
        side = QVBoxLayout(self.controls)
        side.setContentsMargins(16, 16, 16, 16)
        side.setSpacing(12)
        side.addWidget(self.bind(label('sectionTitle'), '01  /  图像来源', '01  /  SOURCE'))
        load = self.bind(QPushButton(), '选择图库文件夹', 'OPEN GALLERY')
        load.setIcon(pixel_icon('folder', '#111827'))
        load.clicked.connect(self.open_folder)
        side.addWidget(load)
        self.folder_name = label()
        side.addWidget(self.folder_name)
        query = self.bind(QPushButton(), '选择查询图', 'OPEN QUERY')
        query.setObjectName('secondaryButton')
        query.clicked.connect(self.open_query)
        side.addWidget(query)
        side.addSpacing(6)
        side.addWidget(self.bind(label('sectionTitle'), '02  /  特征提取', '02  /  FEATURES'))
        self.kind = PixelComboBox()
        self.method = PixelComboBox()
        self.options = [
            (self.kind, [('gray', '灰度像素', 'Grayscale pixels'), ('hist', '颜色直方图', 'RGB histogram'),
                         ('blocks', '分块均值', 'Block means')]),
            (self.method, [('cosine', '余弦相似度', 'Cosine'), ('euclid', '欧氏距离', 'Euclidean'),
                           ('quadratic', '二次型（M 度量）', 'Quadratic (M)'), ('weighted', '加权组合', 'Weighted')]),
        ]
        for box, choices in self.options:
            for key, zh, _ in choices:
                box.addItem(zh, key)
        side.addWidget(self.kind)
        self.kind.currentIndexChanged.connect(self.reindex)
        self.k = PixelSpinBox()
        self.k.setRange(16, 256)
        self.k.setSingleStep(8)
        self.k.setValue(64)
        self.alpha = QDoubleSpinBox()
        self.alpha.setRange(0, 1)
        self.alpha.setSingleStep(.05)
        self.alpha.setValue(.6)
        self.limit = PixelSpinBox()
        self.limit.setRange(1, 1000)
        self.limit.setValue(5)
        side.addLayout(self.field('特征维度 k', 'Feature size k', self.k))
        side.addSpacing(6)
        side.addWidget(self.bind(label('sectionTitle'), '03  /  检索方式', '03  /  METRIC'))
        side.addWidget(self.method)
        side.addLayout(self.field('颜色权重 α', 'Color weight α', self.alpha))
        side.addLayout(self.field('返回数 N', 'Top N', self.limit))
        self.method.currentIndexChanged.connect(self.invalidate)
        self.k.valueChanged.connect(self.rebuild_for_feature_size)
        for spin in (self.alpha, self.limit):
            spin.valueChanged.connect(self.invalidate)
        side.addStretch()
        self.run_button = self.bind(QPushButton(), '开始检索', 'SEARCH')
        self.run_button.clicked.connect(self.retrieve)
        side.addWidget(self.run_button)

        main = QVBoxLayout()
        body.addLayout(main, 1)
        main.addWidget(self.bind(label('sectionTitle'), '图像对比', 'IMAGE COMPARISON'))
        row = QHBoxLayout()
        row.setSpacing(12)
        main.addLayout(row, 1)
        self.query_canvas, self.query_name, _ = self.picture(row, '01  /  查询图', '01  /  QUERY')
        self.hit_canvas, self.hit_name, self.hit_title = self.picture(row, '02  /  最佳匹配', '02  /  BEST MATCH')
        ranking = QFrame()
        ranking.setObjectName('previewCard')
        column = QVBoxLayout(ranking)
        column.addWidget(self.bind(label('sectionTitle'), '03  /  相似度排名', '03  /  SIMILARITY'))
        self.ranking = QListWidget()
        self.ranking.setObjectName('matches')
        self.ranking.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ranking.currentRowChanged.connect(self.show_hit)
        column.addWidget(self.ranking)
        row.addWidget(ranking, 1)
        main.addSpacing(6)
        main.addWidget(self.bind(label('sectionTitle'), '矩阵与正交分解', 'MATRIX & PROJECTION'))
        self.matrix = label('cardTitle')
        self.projection = label()
        main.addWidget(self.matrix)
        main.addWidget(self.projection)
        footer = QHBoxLayout()
        self.status = label('statusBar')
        self.meta = label('statusMeta')
        footer.addWidget(self.status, 1)
        footer.addWidget(self.meta)
        page.addLayout(footer)
        self.translate('zh')

    def bind(self, widget, zh, en):
        self.bindings.append((widget, zh, en))
        return widget

    def field(self, zh, en, widget):
        row = QHBoxLayout()
        row.addWidget(self.bind(label(), zh, en), 1)
        widget.setFixedWidth(108)
        row.addWidget(widget)
        return row

    def picture(self, row, zh, en):
        frame = QFrame()
        frame.setObjectName('previewCard')
        layout = QVBoxLayout(frame)
        title = self.bind(label('sectionTitle'), zh, en)
        layout.addWidget(title)
        canvas = label('previewCanvas')
        canvas.setFixedSize(260, 260)
        canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(canvas, 0, Qt.AlignmentFlag.AlignHCenter)
        name = label('cardTitle')
        name.setFixedWidth(256)
        layout.addWidget(name, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        row.addWidget(frame)
        return canvas, name, title

    def t(self, zh, en):
        return en if self.en else zh

    def translate(self, language):
        self.en = language == 'en'
        for widget, zh, en in self.bindings:
            widget.setText(self.t(zh, en))
        for box, choices in self.options:
            with QSignalBlocker(box):
                for i, (_, zh, en) in enumerate(choices):
                    box.setItemText(i, self.t(zh, en))
        self.k.setSpecialValueText(self.t('全部', 'All'))
        self.refresh()
        self.show_hit(self.ranking.currentRow())

    def open_folder(self):
        path = QFileDialog.getExistingDirectory(self, self.t('选择图库', 'Choose gallery'), str(self.folder))
        if path:
            self.load_folder(Path(path))

    def load_folder(self, folder):
        kind = self.kind.currentData()
        self.index = None
        self.folder = folder
        feature_size = self.k.value()
        self.start(lambda: Index(Gallery.load(folder, feature_size), kind), True)

    def open_query(self):
        patterns = ' '.join('*' + ext for ext in EXTENSIONS)
        path, _ = QFileDialog.getOpenFileName(self, self.t('选择查询图', 'Choose query'),
                                              str(self.folder.parent), self.t('图像', 'Images') + f' ({patterns})')
        if path:
            self.load_query(Path(path))

    def load_query(self, path):
        pixmap = preview(path)
        self.query = None if pixmap.isNull() else path
        self.query_canvas.setPixmap(pixmap)
        self.query_name.setText(path.name if self.query else '')
        self.query_name.setToolTip(str(path))
        self.invalidate()
        if not self.query:
            self.message = ('查询图读取失败', 'Cannot read query image')
            self.refresh()

    def reindex(self):
        if self.index:
            gallery = self.index.gallery
            kind = self.kind.currentData()
            self.index = None
            feature_size = self.k.value()
            self.start(lambda: Index(Gallery.load(self.folder, feature_size), kind), True)
        else:
            self.invalidate()

    def rebuild_for_feature_size(self):
        if self.index:
            self.index = None
            self.start(lambda: Index(Gallery.load(self.folder, self.k.value()),
                                     self.kind.currentData()), True)
        else:
            self.invalidate()

    def invalidate(self):
        if self.kind.currentData() == 'hist' and self.method.currentData() == 'weighted':
            if self.sender() is self.method:
                self.kind.setCurrentIndex(0)
                return
            with QSignalBlocker(self.method):
                self.method.setCurrentIndex(0)
        self.report = None
        self.elapsed = 0
        self.ranking.clear()
        self.hit_canvas.clear()
        self.hit_name.clear()
        self.hit_name.setToolTip('')
        self.message = (('请选择图库', 'Choose a gallery') if not self.index else
                        ('请选择查询图', 'Choose a query') if not self.query else
                        ('就绪', 'Ready'))
        self.refresh()

    def retrieve(self):
        args = (self.query, self.method.currentData(), 0, self.alpha.value(), self.limit.value())
        self.start(lambda: self.index.retrieve(*args), False)

    def start(self, operation, building):
        self.invalidate()
        self.building = building
        self.controls.setEnabled(False)
        self.message = ('正在构建特征矩阵…', 'Building index…') if building else ('正在检索…', 'Searching…')
        self.refresh()
        self.job = Job(operation, self)
        self.job.finished.connect(self.finished)
        self.job.start()

    def finished(self):
        job, self.job = self.job, None
        self.controls.setEnabled(True)
        self.elapsed = job.elapsed
        self.status.setToolTip(job.error)
        if job.error:
            self.message = (('图库为空或无法读取', 'Empty or unreadable gallery') if self.building
                            else ('检索失败，请检查查询图', 'Search failed; check query'))
        elif self.building:
            self.index = job.value
            self.message = ('图库就绪', 'Gallery ready')
        else:
            self.report = job.value
            self.elapsed = self.report.milliseconds
            self.message = ('检索完成', 'Search complete')
            self.populate()
        self.refresh()
        job.deleteLater()

    def populate(self):
        for i, (path, score) in enumerate(self.report.hits, 1):
            item = QListWidgetItem(self.ranking)
            item.setToolTip(str(path))
            widget = QWidget()
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout = QVBoxLayout(widget)
            layout.setContentsMargins(8, 6, 8, 7)
            row = QHBoxLayout()
            title = label('cardTitle')
            title.setText(f'{i:02}  {path.name}')
            title.setMinimumWidth(0)
            title.setSizePolicy(title.sizePolicy().Policy.Ignored, title.sizePolicy().Policy.Preferred)
            value = label('statusMeta')
            value.setText(f'{score:.2%}')
            row.addWidget(title, 1)
            row.addWidget(value)
            layout.addLayout(row)
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 10000)
            bar.setValue(round(abs(score) * 10000))
            bar.setInvertedAppearance(score < 0)
            bar.setObjectName('negative' if score < 0 else 'score')
            bar.setFixedHeight(8)
            layout.addWidget(bar)
            item.setSizeHint(widget.sizeHint())
            self.ranking.setItemWidget(item, widget)
        self.ranking.setCurrentRow(0)

    def show_hit(self, row):
        if not self.report or row < 0:
            self.hit_title.setText(self.t('02  /  最佳匹配', '02  /  BEST MATCH'))
            return
        path, score = self.report.hits[row]
        self.hit_title.setText(f'02  /  TOP {row + 1}     {score:.2%}')
        pixmap = preview(path)
        if pixmap.isNull():
            self.hit_canvas.setText(self.t('图片不可用', 'Image unavailable'))
        else:
            self.hit_canvas.setPixmap(pixmap)
        self.hit_name.setText(path.name)
        self.hit_name.setToolTip(str(path))

    def refresh(self):
        self.run_button.setEnabled(bool(self.index and self.query))
        self.alpha.setEnabled(self.method.currentData() == 'weighted')
        self.status.setText(self.t(*self.message))
        if not self.query:
            self.query_canvas.setText(self.t('等待查询图', 'NO QUERY'))
        if not self.report:
            self.hit_canvas.setText(self.t('等待检索', 'NO MATCH YET'))
        self.folder_name.setText(self.folder.name if self.index else self.t('未载入', 'No gallery'))
        self.folder_name.setToolTip(str(self.folder))
        count = len(self.report.hits) if self.report else 0
        rank = self.index.space.rank if self.index else '-'
        self.meta.setText(f'{self.t("耗时", "Time")} {self.elapsed:.1f} ms    '
                          f'TOP-N {count}    rank(A) = {rank}')
        if self.index:
            gallery = self.index.gallery
            d, n = self.index.space.matrix.shape
            relation = self.t('线性相关', 'Dependent') if rank < n else self.t('线性无关', 'Independent')
            self.matrix.setText(f'A = {d} × {n}    {relation}    {self.t("冗余列", "Redundant")} {n-rank}'
                                f'    {self.t("重复图", "Duplicates")} {gallery.duplicates}'
                                f'    {self.t("跳过", "Skipped")} {gallery.skipped}')
            ratio = f'{self.report.residual:.2%}' if self.report else '-'
            self.projection.setText(f'k = {self.index.gallery.feature_size}    b = QQᵀb + r    '
                                    f'{self.t("正交残差占比", "Relative residual")}  ‖r‖ / ‖b‖ = {ratio}')
            if self.report:
                soluble = self.t('有解', 'solvable') if self.report.augmented_rank == rank else self.t('无解', 'unsolvable')
                self.projection.setText(self.projection.text() +
                                        f'    rank(A|b) = {self.report.augmented_rank}  '
                                        f'Ax=b {soluble}')
        else:
            self.matrix.setText('A = d × n')
            self.projection.setText('b = QQᵀb + r')

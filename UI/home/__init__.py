import down.down as down
import system.data as data_iteam
import find.findsyou as findsyou
import main.thread_pyqt as thread_pyqt
import UI.trans_view as trans_view
import qr.qr_view as qr_view
import main.setting as setting_ui
import recommend.recommend as recommend

data_iteam.rest()
thread_pyqt.DOWN = down
qr_view.down = down

findsyou.detail_ui.DOWN = down.downin
setting_ui.data_iteam = data_iteam
trans_view.OUT = down.downin.base_data.OUTFOLDER

recommend.NovelRecommendDialog.set_value_detail_ui(findsyou.detail_ui)

from .main_window import MainWindow
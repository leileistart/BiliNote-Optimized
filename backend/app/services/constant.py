from app.downloaders.bilibili_downloader import BilibiliDownloader
from app.downloaders.douyin_downloader import DouyinDownloader
from app.downloaders.kuaishou_downloader import KuaiShouDownloader
from app.downloaders.local_downloader import LocalDownloader
from app.downloaders.xiaohongshu_downloader import XiaohongshuDownloader
from app.downloaders.xiaoyuzhou_downloader import XiaoyuzhouDownloader
from app.downloaders.youtube_downloader import YoutubeDownloader

SUPPORT_PLATFORM_MAP = {
    'youtube':YoutubeDownloader(),
    'bilibili':BilibiliDownloader(),
    'xiaohongshu':XiaohongshuDownloader(),
    'xiaoyuzhou':XiaoyuzhouDownloader(),
    'kuaishou':KuaiShouDownloader(),
    'douyin':DouyinDownloader(),
    'local':LocalDownloader()
}

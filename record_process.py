# -*- encoding: utf-8 -*-

import scrapetube
import requests, json, sys, os, psutil, io
from urllib3.util.retry import Retry
from datetime import datetime
import dateutil.parser
import threading
import subprocess, glob
from zoneinfo import ZoneInfo
import mysql.connector

# Database class
# Warning : it's not possible to create two concurrent cursors on the same connection then run a statement on each at the same time
# without having errors such 2013 (HY000): Lost connection to MySQL server during query
# So we use global object self.connection only outside threads and for threads we create a new Mysql connection
class Database():
    def __init__(self, params_database):
        self.params_database = params_database
        self.connection = None
        self.connect()

    def connect(self):
        self.connection = mysql.connector.connect(
                host=self.params_database['mysql_host'],
                user=self.params_database['mysql_user'],
                password=self.params_database['mysql_pwd'],
                database=self.params_database['mysql_database'],
        )
            
    def getConnection(self):
        # Always ensure using a working Mysql connection
        if self.connection is not None and self.connection.is_connected():
            pass
        else:       
            self.connect()
        
        return self.connection

    def __del__(self):
        if self.connection is not None and self.connection.is_connected():
            self.connection.close()

class Program():
    def __init__(self, settings):
        self.settings = settings
        self.tzinfo = ZoneInfo(self.settings['tz'])
        self.initLoggingFile()
        self.initDebug()
        self.sessionGoogleApis = None        
        self.initSessionGoogleApis()        
                    
    def initLoggingFile(self):
        loggingfilename = os.path.dirname(os.path.realpath(__file__)) + "/record_process"
        self.loggingfile = open(loggingfilename + ".log", "a", encoding="utf-8")

    def initDatabase(self):
        try:
            self.db = Database(self.settings['params_database'])
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()

    def initDebug(self):
        self.debug_modes = [{"label": 'normal', 'value': 1}, {"label": 'debug', 'value': 2}]
        self.debug_mode_default = {"label": 'normal', 'value': 2}
        self.debug_mode_selected = self.searchInList(self.debug_modes, 'label', self.settings['level_debug_selected'])

        if self.debug_mode_selected is None:
            # or better : self.debug_mode_selected = self.debug_mode_default
            self.debug_mode_selected = self.searchInList(self.debug_modes, 'label', 'normal')
    
    def getDateNow(self):
        timestamp_now = datetime.now().timestamp()
        date = datetime.fromtimestamp(timestamp_now, self.tzinfo)
        dateString = date.strftime(self.settings['dateFormats']['dateString'])
        dateDBString = date.strftime(self.settings['dateFormats']['dateDBString'])
        dateFileString = date.strftime(self.settings['dateFormats']['dateFileString'])
        
        dateNow = {"object": date, "dateString": dateString, "dateDBString": dateDBString, "dateFileString": dateFileString}
        
        return dateNow

    def searchInList(self, listElements, attribute, value):
        found = None

        for el in listElements:
            if el[attribute] == value:
                found = el
                break

        return found

    def isLogMessage(self, debug_mode_message):
        isLog = False   
        if debug_mode_message['value'] <= self.debug_mode_selected['value']:
            isLog = True
            
        return isLog

    def writelog(self, message, type_message = 'normal'):
        # If type_message don't exist, we select normal one
        debug_mode_message = self.searchInList(self.debug_modes, 'label', type_message)
        if debug_mode_message is None:
            debug_mode_message = self.debug_mode_default

        # Do we print this type_message with the self.debug_mode_selected ?
        if not self.isLogMessage(debug_mode_message):
            return    
        
        dateNow = self.getDateNow()
        self.loggingfile.write(dateNow["dateString"] + " : " + message + "\n")
        # Write in real time
        self.loggingfile.flush()            

    def initSessionGoogleApis(self):
        # Youtube Data API V3 can sometimes return HTTP status 400 and 403 whereas request is valid, and sending this same request succeeds.        
        self.sessionGoogleApis = self.create_session(status_forcelist=(400, 403, 408, 425, 429, 500, 502, 503, 504))

    def create_session(
        self,
        retries=3,
        backoff_factor=1,
        backoff_jitter=0.5,
        allowed_methods=frozenset(["GET", "POST", "HEAD", "OPTIONS"]),
        status_forcelist=(408, 425, 429, 500, 502, 503, 504),
    ):
        """Return a requests Session with sensible retry and backoff defaults."""
        session = requests.Session()

        retry = Retry(
            total=retries,
            backoff_factor=backoff_factor,
            backoff_jitter=backoff_jitter,
            allowed_methods=allowed_methods,
            status_forcelist=status_forcelist,
            raise_on_status=False
        )

        adapter = requests.adapters.HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session
          
    # Used when errors/exceptions occured and when we want to exit right now
    def exitProgram(self):
        self.writelog("Execution had errors")
        self.writelog("Ending program")
        self.clean()
        #sys.exit(1)
        os._exit(1)
    
    # Used at the end of program without errors/exceptions and when errors/exception occured
    def clean(self):
        try:
            # Close Files
            self.loggingfile.close()
        except Exception as e:
            print("Error cleaning up : " + str(e))

    def arrangeListRecords(self, listElements):
        # Put lives as parent and their records as children
        # DB records are sorted by id_live then id_record
        
        newlistElements = []

        last_live = None
        for el in listElements:
            if last_live is not None and el['id_live'] == last_live['id_live']:
                #live = searchInList(newlistElements, 'id_live', el['id_live'])
                live = last_live
            else:
                live = {'id_live': el['id_live'], 'idchannel': el['idchannel'], 'handlechannel': el['handlechannel'], 'idVideo': el['idVideo'], 'title': el['title'],
                'dateFirstStartRecord': el['dateFirstStartRecord'], 'dateFirstStartChat': el['dateFirstStartChat'],
                'dateLastEndRecord': el['dateLastEndRecord'], 'dateLastEndChat': el['dateLastEndChat'],
                'dateStart_YTB': el['dateStart_YTB'], 'dateEnd_YTB': el['dateEnd_YTB'],
                'status_merging_all': el['status_merging_all'], 'status_merging_all_ffmpeg': el['status_merging_all'],
                'date_status_merging_all': el['status_merging_all'], 'records': []}
                newlistElements.append(live)
            
            record = {'id_record': el['id_record'], 'filenumber': el['filenumber'], 'dateStart': el['dateStart'], 'dateEnd': el['dateEnd'],
            'recording_pid': el['recording_pid'], 'recording_live_tool': el['recording_live_tool'], 'status_recording': el['status_recording'],
            'status_recording_record_live_tool': el['status_recording_record_live_tool'],
            'status_recording_duration': el['status_recording_duration'], 'status_recording_duration_ffprobe': el['status_recording_duration_ffprobe'],
            'status_convert': el['status_convert'], 'status_convert_ffmpeg': el['status_convert_ffmpeg'], 'date_status_convert': el['date_status_convert']}
            live['records'].append(record)
            
            last_live = live
        
        return newlistElements
        
    def arrangeListChats(self, listElements):
        # Put lives as parent and their chats as children
        # DB records are sorted by id_live then id_chat
        
        newlistElements = []

        last_live = None
        for el in listElements:
            if last_live is not None and el['id_live'] == last_live['id_live']:
                #live = searchInList(newlistElements, 'id_live', el['id_live'])
                live = last_live
            else:
                live = {'id_live': el['id_live'], 'idchannel': el['idchannel'], 'handlechannel': el['handlechannel'], 'idVideo': el['idVideo'], 'title': el['title'],
                'dateFirstStartRecord': el['dateFirstStartRecord'], 'dateFirstStartChat': el['dateFirstStartChat'],
                'dateLastEndRecord': el['dateLastEndRecord'], 'dateLastEndChat': el['dateLastEndChat'],
                'dateStart_YTB': el['dateStart_YTB'], 'dateEnd_YTB': el['dateEnd_YTB'],
                'status_merging_all': el['status_merging_all'], 'status_merging_all_ffmpeg': el['status_merging_all'],
                'date_status_merging_all': el['status_merging_all'], 'chats': []}
                newlistElements.append(live)
            
            chat = {'id_chat': el['id_chat'], 'filenumber': el['filenumber'], 'dateStart': el['dateStart'], 'dateEnd': el['dateEnd'],
            'chat_pid': el['chat_pid'], 'status_chat': el['status_chat'], 'status_chat_downloader': el['status_chat_downloader']}
            live['chats'].append(chat)
            
            last_live = live
        
        return newlistElements

    def merge_mp4files(self, live, mp4files):   
        idVideo = live['idVideo']
        file_list = f"{self.settings['folder_recording']}filelist_{live['idchannel']}.{idVideo}.txt"
        finalmp4file = f"{self.settings['folder_recording']}video_{live['idchannel']}.{idVideo}.mp4"

        print(f"id_live={live['id_live']} idVideo={idVideo} Starting merge of mp4 files...")
        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Starting merge of mp4 files...", 'normal')
       
        # Computation of mp4 file properties
        mp4files_properties = []
        for mp4file in mp4files:
            audio_properties_obj = None
            processGetAudioInfoMP4 = subprocess.Popen([self.settings['tools']['path_ffmpeg'] + 'ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_name,channels', '-of', 'json', mp4file],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            stdout, stderr = processGetAudioInfoMP4.communicate()
            audio_properties_str = str(stdout.strip())
            
            try:
                audio_properties_obj = json.loads(audio_properties_str)
                audio_properties_streams = audio_properties_obj.get("streams")
            except Exception as e:
                print(f"id_live={live['id_live']} idVideo={idVideo} Impossible to load json string from ffprobe->audio for file={mp4file} exception : {e}, audio_properties_str={audio_properties_str}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Impossible to load json string from ffprobe->audio for file={mp4file} exception : {e}, audio_properties_str={audio_properties_str}", 'normal')
                
            processGetVideoInfoMP4 = subprocess.Popen([self.settings['tools']['path_ffmpeg'] + 'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=codec_name,width,height,pix_fmt', '-of', 'json', mp4file],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            stdout, stderr = processGetVideoInfoMP4.communicate()
            video_properties_str = str(stdout.strip())
            
            video_properties_obj = None
            try:
                video_properties_obj = json.loads(video_properties_str)
                video_properties_streams = video_properties_obj.get("streams")
            except Exception as e:
                print(f"id_live={live['id_live']} idVideo={idVideo} Impossible to load json string from ffprobe->video for file={mp4file} exception : {e}, video_properties_str={video_properties_str}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Impossible to load json string from ffprobe->video for file={mp4file} exception : {e}, video_properties_str={video_properties_str}", 'normal')
            
            mp4files_properties.append({"file": mp4file, "audio": audio_properties_streams, "video": video_properties_streams})
                
        # Verify if all mp4 files have same codecs and codecs properties
        print(f"id_live={live['id_live']} idVideo={idVideo} Verify if all mp4 files have same codecs and codecs properties")        
        selected_method_concat = "concat_demuxer"
        for index, mp4file_properties in enumerate(mp4files_properties):
            if index < len(mp4files_properties) - 1:
                if not (mp4files_properties[index]["audio"] == mp4files_properties[index + 1]["audio"]
                and mp4files_properties[index]["video"] == mp4files_properties[index + 1]["video"]):
                    selected_method_concat = "concat_filter"
                    break
            else:
                break
            
        print(f"id_live={live['id_live']} idVideo={idVideo} Concat method to use is : {selected_method_concat}. mp4files_properties={mp4files_properties}")
        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Concat method to use is : {selected_method_concat}. mp4files_properties={mp4files_properties}")
        
        if selected_method_concat == "concat_demuxer":
            # Method 1 : We launch concatenation
            file_list_string = ''
            for mp4file in mp4files:
                file_list_string = f"{file_list_string}file '{mp4file}'\n"

            print(f"id_live={live['id_live']} idVideo={idVideo} file_list_string : {file_list_string}")
            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} file_list_string : {file_list_string}", 'normal')

            file_list = f"{self.settings['folder_recording']}filelist_{live['idchannel']}.{idVideo}.txt"
            f = open(file_list, "w", encoding="utf-8")
            f.write(file_list_string)
            f.close()
            
            cmd_concat_demuxer = [self.settings['tools']['path_ffmpeg'] + 'ffmpeg', "-f", "concat", "-safe", "0", "-i", file_list, "-c" , "copy", finalmp4file]
            merge = subprocess.Popen(cmd_concat_demuxer, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            
            try:
                db = Database(self.settings['params_database'])
                connection = db.getConnection()
            except Exception as e:
                print(f"[x] Error connecting to database : {e}")
                self.writelog(f"[x] Error connecting to database : {e}", 'normal')
                self.exitProgram()        
            
            params = {'status_merging_all': 'ongoing'}
            self.update_live(db, live, params)
            
            merge.wait()
                
            # Get duration of final file : goal is to detect diff in official stream duration, records in DB and duration of temporary files, and duration of merged mp4
            # To get only duration with no other info : ffprobe -v error -show_entries format=duration -sexagesimal -of default=noprint_wrappers=1:nokey=1 <file>
            # cf https://trac.ffmpeg.org/wiki/FFprobeTips#Formatcontainerduration
            durationMP4 = None
            processGetInfoMP4 = subprocess.Popen([self.settings['tools']['path_ffmpeg'] + 'ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-sexagesimal', '-of',
            'default=noprint_wrappers=1:nokey=1', finalmp4file],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            stdout, stderr = processGetInfoMP4.communicate()
            durationMP4 = str(stdout.strip())
            
            status_merging_all_duration = durationMP4
            if processGetInfoMP4.returncode != 0:
                status_merging_all_duration = str(stderr.strip())
                
            live["status_merging_all_duration"] = status_merging_all_duration
            live["status_merging_all_duration_ffprobe"] = processGetInfoMP4.returncode
            
            dateNow = self.getDateNow()
            live['status_merging_all_ffmpeg'] = merge.returncode
            live['date_status_merging_all'] = dateNow['dateDBString']

            if merge.returncode == 0 and os.path.isfile(finalmp4file) is True:
                print(f"id_live={live['id_live']} idVideo={idVideo} Merge was done without error")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Merge was done without error", 'normal')
                
                live['status_merging_all'] = "finished"
                # Important : keep files in case something wrong is happening and original files are needed
                # os.remove(file_list)
                #for mp4file in mp4files:
                #    if os.path.basename(mp4file) != os.path.basename(finalmp4file):
                #        print("delete file " + mp4file)
                        #os.remove(mp4file)
            else:
                # It would be nice to get stdout of merge command, see record_channel.py in recordLive() function
                print(f"id_live={live['id_live']} idVideo={idVideo} Merge had error : {merge.returncode}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Merge had error : {merge.returncode}", 'normal')
                live['status_merging_all'] = "error"

            # UPDATE live with new status of merging and duration of merged .mp4 file
            # HOW TO : https://stackoverflow.com/questions/11517106/how-to-update-mysql-with-python-where-fields-and-entries-are-from-a-dictionary
            params = {"status_merging_all": live["status_merging_all"], "status_merging_all_ffmpeg": live['status_merging_all_ffmpeg'],
            "date_status_merging_all": live["date_status_merging_all"], "status_merging_all_duration": live["status_merging_all_duration"],
            "status_merging_all_duration_ffprobe": live["status_merging_all_duration_ffprobe"]}

        elif selected_method_concat == "concat_filter":
            # Method 2 : We only log ffmpeg commandline to do it later due to its long duration process
            # ffmpeg command can be something like :
            # ffmpeg -i 1.mp4 -i 2.mp4 -filter_complex "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[outv][outa]" -map "[outv]" -map "[outa]" output.mp4
            # or : ffmpeg -i 1.mp4 -i 2.mp4 -filter_complex "[0:v]scale=width:height,setsar=1[v0];[1:v]scale=width:height,setsar=1[v1];[v0][0:a][v1][1:a]concat=n=2:v=1:a=1[outv][outa]" -map "[outv]" -map "[outa]" output.mp4
            
            # UPDATE live with new status of merging
            live['status_merging_all'] = "finished"
            params = {'status_merging_all': live['status_merging_all']}
            
            cmd_concat_filter = f"{self.settings['tools']['path_ffmpeg']}ffmpeg "
            cmd_concat_filter += " ".join(f"-i {value}" for value in mp4files)
            cmd_concat_filter += " -filter_complex"
            
            # Something like : [0:v][0:a][1:v][1:a]
            filter_complex_base_pre = '"' + "".join(f"[{index}:v][{index}:a]" for index, value in enumerate(mp4files))
            
            # Something like : [0:v]scale=width:height,setsar=1[v0];[1:v]scale=width:height,setsar=1[v1];[v0][0:a][v1][1:a]
            filter_complex_resolution_pre = '"' + "".join(f"[{index}:v]scale=width:height,setsar=1[v{index}];" for index, value in enumerate(mp4files)) 
            filter_complex_resolution_pre += "".join(f"[v{index}][{index}:a]" for index, value in enumerate(mp4files))
            
            # Something like : concat=n=2:v=1:a=1[outv][outa] -map "[outv]" -map "[outa]"
            filter_complex_post = f"concat=n={len(mp4files)}:v=1:a=1[outv][outa]\" -map \"[outv]\" -map \"[outa]\""
            
            filter_complex_base_str = f"{filter_complex_base_pre}{filter_complex_post}"
            filter_complex_resolution_str = f"{filter_complex_resolution_pre}{filter_complex_post}"
            
            print(f"id_live={live['id_live']} idVideo={idVideo} commandline to use to concat files : {cmd_concat_filter} {filter_complex_base_str} {finalmp4file}. Warning if video resolution are different, please adjust resolution in commandline : {cmd_concat_filter} {filter_complex_resolution_str} {finalmp4file}")
            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} commandline to use to concat files : {cmd_concat_filter} {filter_complex_base_str} {finalmp4file}. Warning if video resolution are different, please adjust resolution in commandline : {cmd_concat_filter} {filter_complex_resolution_str} {finalmp4file}", 'normal')
            
        # UPDATE live with new status of merging
        # HOW TO : https://stackoverflow.com/questions/11517106/how-to-update-mysql-with-python-where-fields-and-entries-are-from-a-dictionary
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
            cursor = connection.cursor(prepared=True, dictionary=True)
            update_live_query = 'UPDATE lives SET {values} WHERE id_live = {id_live}'.format(values=', '.join('{}=%s'.format(keys) for keys in params), id_live=live["id_live"])
            cursor.execute(update_live_query, list(params.values()))
            connection.commit()
            cursor.close()
        except mysql.connector.Error as ex:
            print(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with new status of merging : {ex}")
            self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with new status of merging : {ex}", 'normal')
            self.exitProgram()              
        
        # Close Mysql connection
        try:
            connection.close()
        except mysql.connector.Error as ex:
            pass
        
    def update_live(self, db, live, params):
        idVideo = live['idVideo']
        try:
            print(f"id_live={live['id_live']} idVideo={idVideo} Update live with values : {params}")
            connection = db.getConnection()
            cursor = connection.cursor(prepared=True, dictionary=True)
            update_live_query = 'UPDATE lives SET {values} WHERE id_live = {id_live}'.format(values=', '.join('{}=%s'.format(keys) for keys in params), id_live=live["id_live"])
            cursor.execute(update_live_query, list(params.values()))
            connection.commit()
            cursor.close()
        except mysql.connector.Error as ex:
            print(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with new values {params} : {ex}")
            self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with new values {params} : {ex}", 'normal')
            self.exitProgram()                      

    def process_logfile(self, process, filename):
        # Save stdout/stderr of process
        # See solutions here : https://stackoverflow.com/questions/2804543/read-subprocess-stdout-line-by-line
        logfile = open(filename, 'w', encoding="utf-8")
        for line in io.TextIOWrapper(process.stdout, encoding="utf-8"):
            dateNow = self.getDateNow()
            message = dateNow["dateString"] + " : " + line.rstrip() + "\n"
            logfile.write(message)
            # Write in real time
            logfile.flush()
        
        logfile.close()

    def downloadVideosFilesNotProcessed(self, live):
        url = "https://www.youtube.com/watch?v=" + live['idVideo']       
        cmd_download = [self.settings['tools']['path_yt-dlp'] + 'yt-dlp',
        '--ffmpeg-location', self.settings['tools']['path_ffmpeg'] + 'ffmpeg', *self.settings['download_files_not_processed']['yt-dlp_options']]
        
        if self.settings['cookies']:
            cmd_download.extend(['--cookies', self.settings['cookies']])
                                    
        cmd_download.append(url)
        
        print(f"id_live={live['id_live']} idVideo={live['idVideo']} yt-dlp commandline : {cmd_download}")
        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} yt-dlp commandline : {cmd_download}", 'normal')
        try:
            downloadProcess = subprocess.Popen(cmd_download, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

            # Record yt-dlp stderr and stdout to file
            logfile = f"{self.settings['folder_recording']}temp_downloading_files_{live['idVideo']}.log"
            if os.path.isfile(logfile):
                os.remove(logfile)
            
            dl_yt_dlp_logfile_thread = threading.Thread(target=self.process_logfile, args=(downloadProcess, logfile))
            dl_yt_dlp_logfile_thread.start()
        except Exception as e:
            print(f"id_live={live['id_live']} idVideo={live['idVideo']} Error launching yt-dlp to download files : exception={e}")
            self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} Error launching yt-dlp to download files : exception={e}", 'normal')
            
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()        
        
        params = {'status_downloading_not_processed': 'ongoing'}
        self.update_live(db, live, params)
        
        downloadProcess.wait()
        
        print(f"id_live={live['id_live']} idVideo={live['idVideo']} downloading files has ended with returncode={downloadProcess.returncode} : {logfile}")
        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} downloading files has ended with returncode={downloadProcess.returncode} : {logfile}", 'normal')
        
        if downloadProcess.returncode == 0:
            status_downloading_not_processed = 'finished'
        else:
            status_downloading_not_processed = 'error'
               
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()
        
        params = {'status_downloading_not_processed': status_downloading_not_processed}
        self.update_live(db, live, params)
        
    def process_download_videos_not_processed(self):
        # ************** Download files of not processed lives from Youtube (video, audio, subs or infos that yt-dlp can save in a file (description, title, etc...)) *********
        # Downloading after end of live can be useful if : you use record_channel only to record chat, if live recording failed or missed some segments,
        # you prefer higher quality, you want to save title and description and other metadata accessible by yt-dlp, etc...)
        # Youtube takes some hours to process a livestream to make a VOD, so it's important to not rely on it and also download live in post-live status.
        
        print("Downloading files of not processed lives after their ending")
        
        if self.settings['download_files_not_processed']['enabled'] is False:
            print(f"Downloading files of not processed lives is disabled")
            self.writelog(f"Downloading files of not processed lives is disabled", 'normal')
            return
        
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()
        
        if self.settings['download_files_not_processed']['enabled'] is True:
            downloadThreadList = []            
            try:
                select_livesD_query = """SELECT * FROM lives
                WHERE lives.status_downloading_not_processed IS NULL
                ORDER BY lives.id_live ASC"""
                connection = db.getConnection()
                cursor = connection.cursor(prepared=True, dictionary=True)
                params = {}
                cursor.execute(select_livesD_query, params)
                lives_downloading_files_todo = cursor.fetchall()
                if len(lives_downloading_files_todo) == 0:
                    print("No not processed live needs downloading video files")
                    self.writelog("No not processed live needs downloading video files", 'normal')
                cursor.close()
            except mysql.connector.Error as ex:
                print(f"[x] Mysql Error SELECT not processed lives with records where video files has to be checked : {ex}")
                self.writelog(f"[x] Mysql Error SELECT not processed lives with records where video files has to be checked : {ex}", 'normal')
                self.exitProgram()

            if len(lives_downloading_files_todo) > 0:
                print("Browse not processed lives with downloading to do")
                self.writelog("Browse not processed lives with downloading to do", 'normal')
                for live in lives_downloading_files_todo:
                    idVideo = live['idVideo']
                    isRunning = False
                    if live['dateEnd_YTB'] is None:
                        try:
                            streams = scrapetube.get_channel(live['idchannel'], content_type="streams", limit=30, cookies=self.settings['cookies'], sort_by="newest")
                            list_streams = list(streams)
                        except Exception as e:
                            print(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}")
                            self.writelog(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}", 'normal')
                            continue
                        
                        for stream in list_streams:
                            if live['idVideo'] == stream['videoId'] and stream['is_live'] is True:
                                isRunning = True
                                break
                
                    if isRunning is False:
                        # UPDATE live with dateEnd_YTB if empty
                        dateEnd_YTB = None
                        if live['dateEnd_YTB'] is None:
                            videosInfosURL = "https://www.googleapis.com/youtube/v3/videos?key=" + self.settings['YoutubeAPIV3']['youtubeKey'] + "&id=" + idVideo + \
                            "&part=snippet,contentDetails,statistics,liveStreamingDetails"
                            print(videosInfosURL)
                            try:
                                response = self.sessionGoogleApis.get(videosInfosURL, timeout=(3.05, 20))
                                videosInfosResponse = response.text
                                if response.status_code == 200:
                                    video_json = json.loads(videosInfosResponse)       
                                    item = video_json.get('items')[0]
                                    actualEndTime = item.get('liveStreamingDetails').get('actualEndTime')
                                    # Convert datetime iso 2025-12-06T17:30:42Z to 2025-12-06 17:30:42
                                    actualEndTime_object = dateutil.parser.isoparse(actualEndTime)
                                    dateEnd_YTB = actualEndTime_object.astimezone(self.tzinfo).strftime(self.settings['dateFormats']['dateDBString'])
                            except Exception as e:
                                # Not a problem if something's wrong in this request
                                print(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}", 'normal')
                        
                            if dateEnd_YTB is not None:
                                params['dateEnd_YTB'] = dateEnd_YTB
                                try:
                                    connection = db.getConnection()
                                    cursor = connection.cursor(prepared=True, dictionary=True)
                                    update_live_query = 'UPDATE lives SET {values} WHERE id_live = {id_live}'.format(values=', '.join('{}=%s'.format(keys) for keys in params), id_live=live["id_live"])
                                    cursor.execute(update_live_query, list(params.values()))
                                    connection.commit()
                                    cursor.close()
                                except mysql.connector.Error as ex:
                                    print(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}")
                                    self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}", 'normal')
                                    self.exitProgram()
                        
                        # Start downloading files in a thread 
                        downloadThread = threading.Thread(target=self.downloadVideosFilesNotProcessed, args=[live])
                        downloadThreadList.append(downloadThread)
                        downloadThread.start()                       
                    else:
                        print(f"id_live={live['id_live']} idVideo={live['idVideo']} Stream is still up on Youtube, we skip downloading files of not processed lives")
                        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} Stream is still up on Youtube, we skip downloading files of not processed lives", 'normal')
                    
                # Wait for all threads to finish
                for t in downloadThreadList:
                    t.join()

    def downloadVideosFilesProcessed(self, live):
        url = "https://www.youtube.com/watch?v=" + live['idVideo']       
        cmd_download = [self.settings['tools']['path_yt-dlp'] + 'yt-dlp',
        '--ffmpeg-location', self.settings['tools']['path_ffmpeg'] + 'ffmpeg', *self.settings['download_files_processed']['yt-dlp_options']]
        
        if self.settings['cookies']:
            cmd_download.extend(['--cookies', self.settings['cookies']])
                                    
        cmd_download.append(url)
        
        print(f"id_live={live['id_live']} idVideo={live['idVideo']} yt-dlp commandline : {cmd_download}")
        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} yt-dlp commandline : {cmd_download}", 'normal')
        try:
            downloadProcess = subprocess.Popen(cmd_download, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

            # Record yt-dlp stderr and stdout to file
            logfile = f"{self.settings['folder_recording']}downloading_files_{live['idVideo']}.log"
            if os.path.isfile(logfile):
                os.remove(logfile)
            
            dl_yt_dlp_logfile_thread = threading.Thread(target=self.process_logfile, args=(downloadProcess, logfile))
            dl_yt_dlp_logfile_thread.start()
        except Exception as e:
            print(f"id_live={live['id_live']} idVideo={live['idVideo']} Error launching yt-dlp to download files : exception={e}")
            self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} Error launching yt-dlp to download files : exception={e}", 'normal')
            
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()        
        
        params = {'status_downloading_processed': 'ongoing'}
        self.update_live(db, live, params)
        
        downloadProcess.wait()
        
        print(f"id_live={live['id_live']} idVideo={live['idVideo']} downloading files has ended with returncode={downloadProcess.returncode} : {logfile}")
        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} downloading files has ended with returncode={downloadProcess.returncode} : {logfile}", 'normal')
        
        # Check if livestream is in Post-live mode. If true, we try downloading later
        # String to search : "does not pass filter (live_status=was_live)" // Better than "Video is in Post-Live Manifestless mode"
        is_post_live = False
        if os.path.isfile(logfile):
            with open(logfile, "r", encoding="utf-8") as downloading_log:
                for line in downloading_log:
                    if "does not pass filter (live_status=was_live)" in line:
                        is_post_live = True
                        print(f"id_live={live['id_live']} idVideo={live['idVideo']} livestream is in post live mode, we try downloading later\nLine={line}")
                        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} livestream is in post live mode, we try downloading later\nLine={line}", 'normal')
                        break
        
        if is_post_live is True:
            status_downloading_processed = None
        else:        
            if downloadProcess.returncode == 0:
                status_downloading_processed = 'finished'
            else:
                status_downloading_processed = 'error'
               
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()
        
        params = {'status_downloading_processed': status_downloading_processed}
        self.update_live(db, live, params)
        
    def process_download_videos_processed(self):
        # ************** Download files of processed lives from Youtube (video, audio, subs or infos that yt-dlp can save in a file (description, title, etc...)) *********
        # Downloading after end of live can be useful if : you use record_channel only to record chat, if live recording failed or missed some segments,
        # you prefer higher quality, you want to save title and description and other metadata accessible by yt-dlp, etc...)
        
        print("Downloading files of processed lives after their ending")
        
        if self.settings['download_files_processed']['enabled'] is False:
            print(f"Downloading files of processed lives is disabled")
            self.writelog(f"Downloading files of processed lives is disabled", 'normal')
            return
        
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()
        
        if self.settings['download_files_processed']['enabled'] is True:
            downloadThreadList = []            
            try:
                select_livesD_query = """SELECT * FROM lives
                WHERE lives.status_downloading_processed IS NULL
                ORDER BY lives.id_live ASC"""
                connection = db.getConnection()
                cursor = connection.cursor(prepared=True, dictionary=True)
                params = {}
                cursor.execute(select_livesD_query, params)
                lives_downloading_files_todo = cursor.fetchall()
                if len(lives_downloading_files_todo) == 0:
                    print("No processed live needs downloading video files")
                    self.writelog("No processed live needs downloading video files", 'normal')
                cursor.close()
            except mysql.connector.Error as ex:
                print(f"[x] Mysql Error SELECT processed lives with records where video files has to be checked : {ex}")
                self.writelog(f"[x] Mysql Error SELECT processed lives with records where video files has to be checked : {ex}", 'normal')
                self.exitProgram()

            if len(lives_downloading_files_todo) > 0:
                print("Browse processed lives with downloading to do")
                self.writelog("Browse processed lives with downloading to do", 'normal')
                for live in lives_downloading_files_todo:
                    idVideo = live['idVideo']
                    isRunning = False
                    if live['dateEnd_YTB'] is None:
                        try:
                            streams = scrapetube.get_channel(live['idchannel'], content_type="streams", limit=30, cookies=self.settings['cookies'], sort_by="newest")
                            list_streams = list(streams)
                        except Exception as e:
                            print(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}")
                            self.writelog(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}", 'normal')
                            continue
                        
                        for stream in list_streams:
                            if live['idVideo'] == stream['videoId'] and stream['is_live'] is True:
                                isRunning = True
                                break
                
                    if isRunning is False:
                        # UPDATE live with dateEnd_YTB if empty
                        dateEnd_YTB = None
                        if live['dateEnd_YTB'] is None:
                            videosInfosURL = "https://www.googleapis.com/youtube/v3/videos?key=" + self.settings['YoutubeAPIV3']['youtubeKey'] + "&id=" + idVideo + \
                            "&part=snippet,contentDetails,statistics,liveStreamingDetails"
                            print(videosInfosURL)
                            try:
                                response = self.sessionGoogleApis.get(videosInfosURL, timeout=(3.05, 20))
                                videosInfosResponse = response.text
                                if response.status_code == 200:
                                    video_json = json.loads(videosInfosResponse)       
                                    item = video_json.get('items')[0]
                                    actualEndTime = item.get('liveStreamingDetails').get('actualEndTime')
                                    # Convert datetime iso 2025-12-06T17:30:42Z to 2025-12-06 17:30:42
                                    actualEndTime_object = dateutil.parser.isoparse(actualEndTime)
                                    dateEnd_YTB = actualEndTime_object.astimezone(self.tzinfo).strftime(self.settings['dateFormats']['dateDBString'])
                            except Exception as e:
                                # Not a problem if something's wrong in this request
                                print(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}", 'normal')
                        
                            if dateEnd_YTB is not None:
                                params['dateEnd_YTB'] = dateEnd_YTB
                                try:
                                    connection = db.getConnection()
                                    cursor = connection.cursor(prepared=True, dictionary=True)
                                    update_live_query = 'UPDATE lives SET {values} WHERE id_live = {id_live}'.format(values=', '.join('{}=%s'.format(keys) for keys in params), id_live=live["id_live"])
                                    cursor.execute(update_live_query, list(params.values()))
                                    connection.commit()
                                    cursor.close()
                                except mysql.connector.Error as ex:
                                    print(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}")
                                    self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}", 'normal')
                                    self.exitProgram()
                        
                        # Start downloading files in a thread 
                        downloadThread = threading.Thread(target=self.downloadVideosFilesProcessed, args=[live])
                        downloadThreadList.append(downloadThread)
                        downloadThread.start()                       
                    else:
                        print(f"id_live={live['id_live']} idVideo={live['idVideo']} Stream is still up on Youtube, we skip downloading files of processed lives")
                        self.writelog(f"id_live={live['id_live']} idVideo={live['idVideo']} Stream is still up on Youtube, we skip downloading files of processed lives", 'normal')
                    
                # Wait for all threads to finish
                for t in downloadThreadList:
                    t.join()
            
    def process_videos(self):
        print("Process videos files")
        
        if self.settings['process_video']['enabled'] is False:
            print(f"Processing of videos files is disabled")
            self.writelog(f"Processing of videos files is disabled", 'normal')
            return
        
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()
        
        try:
            select_livesR_query = """SELECT * FROM lives, records WHERE lives.id_live = records.id_live
            AND lives.status_merging_all IS NULL
            ORDER BY lives.id_live, records.id_record ASC"""
            connection = db.getConnection()
            cursor = connection.cursor(prepared=True, dictionary=True)
            params = {}
            cursor.execute(select_livesR_query, params)
            lives_records_todo = cursor.fetchall()
            if len(lives_records_todo) == 0:
                print("No live needs processing on video files")
                self.writelog("No live needs processing on video files", 'normal')
            else:
                # Assemble an array with lives as parents and records as children
                lives_records_todo = self.arrangeListRecords(lives_records_todo)
            cursor.close()
        except mysql.connector.Error as ex:
            print(f"[x] Mysql Error SELECT lives with records where video files has to be checked : {ex}")
            self.writelog(f"[x] Mysql Error SELECT lives with records where video files has to be checked : {ex}", 'normal')
            self.exitProgram()

        if len(lives_records_todo) > 0:
            mergeThreadList = []
            print("Browse lives with operations to do on video files")
            self.writelog("Browse lives with operations to do on video files", 'normal')

            # Loop on lives where video files hasn't been processed
            for live in lives_records_todo:
                url = "https://www.youtube.com/watch?v=" + live['idVideo']
                idVideo = live['idVideo']
                isRunning = False
                
                print('\n')
                print(f"id_live={live['id_live']} idVideo={idVideo} Some video files hasn't been processed")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Some video files hasn't been processed", 'normal')

                # Get last record of live from DB
                lastRecord = live['records'][len(live['records']) - 1]
                print(f"id_live={live['id_live']} idVideo={idVideo} lastRecord : {lastRecord}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} lastRecord : {lastRecord}", 'normal')
                resultmp4file = f"{self.settings['folder_recording']}video_{live['idchannel']}.{idVideo}.mp4"
                print(f"id_live={live['id_live']} idVideo={idVideo} resultmp4file : {resultmp4file}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} resultmp4file : {resultmp4file}", 'normal')

                # Check if live is streaming right now from database. If info isn't available, we'll check on Youtube
                if live['dateEnd_YTB'] is None:
                    # Check if live is streaming right now from Youtube
                    # It can be replaced by a call to Youtube API V3 /videos or a call to YTB video url and get videoDetails->isLive
                    # 2 streams can be running at the same time on same channel
                    # Get last streams of channel
                    try:
                        streams = scrapetube.get_channel(live['idchannel'], content_type="streams", limit=30, cookies=self.settings['cookies'], sort_by="newest")
                        list_streams = list(streams)
                    except Exception as e:
                        print(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}")
                        self.writelog(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}", 'normal')
                        continue
                    
                    for stream in list_streams:
                        if idVideo == stream['videoId'] and stream['is_live'] is True:
                            isRunning = True
                            break
                
                if isRunning is False:
                    exitLive = False
                    # UPDATE live with dateEnd_YTB if empty
                    dateEnd_YTB = None
                    if live['dateEnd_YTB'] is None:
                        videosInfosURL = "https://www.googleapis.com/youtube/v3/videos?key=" + self.settings['YoutubeAPIV3']['youtubeKey'] + "&id=" + idVideo + \
                        "&part=snippet,contentDetails,statistics,liveStreamingDetails"
                        print(videosInfosURL)
                        try:
                            response = self.sessionGoogleApis.get(videosInfosURL, timeout=(3.05, 20))
                            videosInfosResponse = response.text
                            if response.status_code == 200:
                                video_json = json.loads(videosInfosResponse)       
                                item = video_json.get('items')[0]
                                actualEndTime = item.get('liveStreamingDetails').get('actualEndTime')
                                # Convert datetime iso 2025-12-06T17:30:42Z to 2025-12-06 17:30:42
                                actualEndTime_object = dateutil.parser.isoparse(actualEndTime)
                                dateEnd_YTB = actualEndTime_object.astimezone(self.tzinfo).strftime(self.settings['dateFormats']['dateDBString'])
                        except Exception as e:
                            # Not a problem if something's wrong in this request
                            print(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}", 'normal')
                    
                        if dateEnd_YTB is not None:
                            params['dateEnd_YTB'] = dateEnd_YTB
                            try:
                                connection = db.getConnection()
                                cursor = connection.cursor(prepared=True, dictionary=True)
                                update_live_query = 'UPDATE lives SET {values} WHERE id_live = {id_live}'.format(values=', '.join('{}=%s'.format(keys) for keys in params), id_live=live["id_live"])
                                cursor.execute(update_live_query, list(params.values()))
                                connection.commit()
                                cursor.close()
                            except mysql.connector.Error as ex:
                                print(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}")
                                self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}", 'normal')
                                self.exitProgram()
    
                    # Check if all processes of record_live_tool for this live have terminated
                    proc_record_live_tool_running = []
                    for liveRecord in live['records']:                   
                        if liveRecord['recording_pid'] is not None and psutil.pid_exists(liveRecord['recording_pid']) is True:
                            try:
                                proc = psutil.Process(liveRecord['recording_pid'])
                                if (proc.cmdline()[1] == self.settings['tools']['path_' + liveRecord['recording_live_tool']] + liveRecord['recording_live_tool']
                                and url in proc.cmdline()
                                and any(arg.startswith(f"{self.settings['folder_recording']}video_{live['idchannel']}.{idVideo}.{liveRecord['filenumber']}.") for arg in proc.cmdline())
                                ):
                                    proc_record_live_tool_running.append({
                                        "record": liveRecord,
                                        "process": {
                                            "pid": proc.pid,
                                            "name": proc.name(),
                                            "status": proc.status(),
                                            "create_time": datetime.fromtimestamp(proc.create_time(), self.tzinfo).strftime(self.settings['dateFormats']['dateString'])
                                        }
                                    })
                            except Exception as e:
                                print(f"[x] id_live={live['id_live']} idVideo={idVideo} Impossible to get {liveRecord['recording_live_tool']} process (PID={liveRecord['recording_pid']}) informations for video recording : {e}")
                                self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Impossible to get {liveRecord['recording_live_tool']} process (PID={liveRecord['recording_pid']}) informations for video recording : {e}", 'normal')
                                # We continue normally
                                            
                    # Before trying to merge mp4 files together, we make sure for streamlink records that all .ts are converted to .mp4 (case of crash of record_channel.py or error in conversion process in record_channel.py)
                    # and for yt-dlp that we have mp4 files in MPEG-4 format and not MPEG-TS (case where yt-dlp didn't do it)
                    # In addition to wait termination of all processes of record_live_tool, we wait seconds_before_action seconds before doing that, as a security
                    if len(proc_record_live_tool_running) == 0:
                        tsfiles = []
                        mp4files = []
                        mp4_mpegts_files = []
                        f_files_without_merge = []
                        
                        for record in live['records']:
                            basefile = f"{self.settings['folder_recording']}video_{live['idchannel']}.{idVideo}"
                            basefilenumber = f"{basefile}.{record['filenumber']}"
                            tsfile = f"{basefilenumber}.ts"
                            mp4file = f"{basefilenumber}.mp4"
                            tempmp4file = f"{basefilenumber}.temp.mp4"
                            if lastRecord['recording_live_tool'] == 'streamlink':
                                # XXX.ts files
                                if os.path.isfile(tsfile):
                                    print(f"id_live={live['id_live']} idVideo={idVideo} .ts file present : {tsfile}")
                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} .ts file present : {tsfile}", 'normal')                        
                                
                                    # First, we convert remaining .ts file to .mp4, if success they will be added to mp4files list
                                    timestamp_now = datetime.now().timestamp()
                                    time_diff_seconds = timestamp_now - os.path.getmtime(tsfile)
                                    if time_diff_seconds > self.settings['process_video']['seconds_before_action']:
                                        print(f"id_live={live['id_live']} idVideo={idVideo} Live is not running, .ts is older than {self.settings['process_video']['seconds_before_action']} seconds but still present : {tsfile}, we convert it to mp4")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Live is not running, .ts is older than {self.settings['process_video']['seconds_before_action']} seconds but still present : {tsfile}, we convert it to mp4", 'normal')

                                        convert = subprocess.Popen([self.settings['tools']['path_ffmpeg'] + 'ffmpeg', "-i", tsfile, "-c", "copy", mp4file],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
                                        convert.wait()
                                        
                                        if convert.returncode == 0 and os.path.isfile(mp4file) is True:
                                            print(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .ts file to mp4 succeeded : {mp4file}")
                                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .ts file to mp4 succeeded : {mp4file}", 'normal')
                                            # Important : keep files in case something wrong is happening and original files are needed
                                            #os.remove(tsfile)
                                            os.rename(tsfile, tsfile + '.old')
                                            mp4files.append(mp4file)
                                        else:
                                            print(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .ts file to mp4 encountered a problem. convert.returncode={convert.returncode}, isfile={os.path.isfile(mp4file)} : {mp4file}")
                                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .ts file to mp4 encountered a problem. convert.returncode={convert.returncode}, isfile={os.path.isfile(mp4file)} : {mp4file}", 'normal')
                                            tsfiles.append(tsfile)
                                    else:
                                        print(f"id_live={live['id_live']} idVideo={idVideo} Live is not running, .ts is younger than {self.settings['process_video']['seconds_before_action']} seconds so we don't do anything : {tsfile}")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Live is not running, .ts is younger than {self.settings['process_video']['seconds_before_action']} seconds so we don't do anything : {tsfile}", 'normal')
                                        tsfiles.append(tsfile)

                                # XXX.mp4 files
                                if os.path.isfile(mp4file):
                                    print(f"id_live={live['id_live']} idVideo={idVideo} .mp4 file present : {mp4file}")
                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} .mp4 file present : {mp4file}", 'normal')
                                    mp4files.append(mp4file)
                            elif lastRecord['recording_live_tool'] == 'yt-dlp':
                                # XXX.mp4 file
                                if os.path.isfile(mp4file):
                                    print(f"id_live={live['id_live']} idVideo={idVideo} .mp4 file present : {mp4file}")
                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} .mp4 file present : {mp4file}", 'normal')
                                    
                                    # We verify that each mp4 are in MPEG-4 format and not MPEG-TS. If yes, we wait seconds_before_action, then we convert it in MPEG-4
 
                                    # Check if file is in MPEG-TS format
                                    formatFileMP4 = None
                                    processGetInfoMP4 = subprocess.Popen([self.settings['tools']['path_ffmpeg'] + 'ffprobe', '-v', 'error', '-show_entries', 'format=format_name',  '-of',
                                    'default=noprint_wrappers=1:nokey=1', mp4file],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                                    stdout, stderr = processGetInfoMP4.communicate()
                                    formatFileMP4 = str(stdout.strip())
                                    
                                    if formatFileMP4 == "mpegts":
                                        print(f"[x] id_live={live['id_live']} idVideo={{idVideo}} {mp4file} is in MPEG-TS format, it needs to be converted in MPEG-4 format")
                                        self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} {mp4file} is in MPEG-TS format, it needs to be converted in MPEG-4 format", 'normal')
                                        
                                        timestamp_now = datetime.now().timestamp()
                                        time_diff_seconds = timestamp_now - os.path.getmtime(mp4file)
                                        if time_diff_seconds > self.settings['process_video']['seconds_before_action']:
                                            print(f"id_live={live['id_live']} idVideo={idVideo} Live is not running, {mp4file} is older than {self.settings['process_video']['seconds_before_action']} seconds but in MPEG-TS format, we convert it to MPEG-4 format")
                                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Live is not running, {mp4file} is older than {self.settings['process_video']['seconds_before_action']} seconds but in MPEG-TS format, we convert it to MPEG-4 format", 'normal')
                                                                                       
                                            convert = subprocess.Popen([self.settings['tools']['path_ffmpeg'] + 'ffmpeg', "-i", mp4file, "-c", "copy", tempmp4file],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
                                            convert.wait()
                                            
                                            if convert.returncode == 0 and os.path.isfile(tempmp4file) is True:
                                                print(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .mp4 in MPEG-TS format to MPEG-4 format succeeded : {tempmp4file}")
                                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .mp4 in MPEG-TS format to MPEG-4 format succeeded : {tempmp4file}", 'normal')
                                                # Important : keep files in case something wrong is happening and original files are needed
                                                os.rename(mp4file, mp4file + '.old')
                                                os.rename(tempmp4file, mp4file)
                                                mp4files.append(mp4file)
                                            else:
                                                print(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .mp4 in MPEG-TS format to MPEG-4 format encountered a problem. convert.returncode={convert.returncode}, isfile={os.path.isfile(tempmp4file)} : {tempmp4file}")
                                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Conversion of remaining .mp4 in MPEG-TS format to MPEG-4 format encountered a problem. convert.returncode={convert.returncode}, isfile={os.path.isfile(tempmp4file)} : {tempmp4file}", 'normal')
                                                mp4_mpegts_files.append(mp4file)
                                        else:
                                            mp4_mpegts_files.append(mp4file)
                                    else:
                                        mp4files.append(mp4file)
                                                
                                # XXX.temp.mp4 file. yt-dlp has started merging audio and video files, we wait merge end and go to next live
                                elif os.path.isfile(tempmp4file):
                                    print(f"id_live={live['id_live']} idVideo={idVideo} {tempmp4file} file present (yt-dlp has started merging), we skip")
                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} {tempmp4file} file present (yt-dlp has started merging), we skip", 'normal')
                                    exitLive = True
                                else:
                                    fragment_files = glob.glob(f"{basefilenumber}.f*.*")
                                    fragment_files = sorted(fragment_files, key=os.path.getmtime, reverse=True)
                                    if len(fragment_files) > 0:
                                        # If there's a least one file basefilenumber.fXXX.YYY, we don't do the merge automatically all records.
                                        # First, merge of missing mp4 would have to be done, using basefilenumber.fXXX.YYY files
                                        # Something like that : ffmpeg -i basefilenumber.fXXX.ext -i basefilenumber.fYYY.ext -c copy -movflags +faststart basefilenumber.mp4
                                        print(f"id_live={live['id_live']} idVideo={idVideo} {mp4file} isn't present and there are fragment files. Merging of audio and video needs to be done.\n Fragment files={fragment_files}")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} {mp4file} isn't present and there are fragment files. Merging of audio and video needs to be done.\n Fragment files={fragment_files}", 'normal')
                                        
                                        # We merge audio and video streams only if mot recent fragment file is older than seconds_before_action seconds
                                        timestamp_now = datetime.now().timestamp()
                                        time_diff_seconds = timestamp_now - os.path.getmtime(fragment_files[0])
                                        if time_diff_seconds > self.settings['process_video']['seconds_before_action']:
                                            # Gather destination filenames in yt-dlp.log
                                            # Check in yt-dlp.log [download] Destination: string and keep right part
                                            f_dest_filenames = []                                     
                                            record_yt_dlp_logfile = f"{self.settings['folder_recording']}{lastRecord['recording_live_tool']}_{live['idchannel']}.{live['idVideo']}.{record['filenumber']}.txt"
                                            if os.path.isfile(record_yt_dlp_logfile):
                                                marker = "[download] Destination:"
                                                with open(record_yt_dlp_logfile, "r", encoding="utf-8") as record_log:
                                                    for line in record_log:
                                                        if marker in line:
                                                            f_filename = line.split(marker, 1)[1].strip()
                                                            if os.path.isfile(f_filename):
                                                                f_dest_filenames.append(f_filename)
                                                
                                                if len(f_dest_filenames) > 0:                                            
                                                    merge_cmd = [self.settings['tools']['path_ffmpeg'] + 'ffmpeg']
                                                    for f in f_dest_filenames:
                                                        merge_cmd.extend(["-i", f])
                                                    merge_cmd.extend(["-c", "copy", "-movflags", "+faststart", mp4file])
                                                    
                                                    print(f"id_live={live['id_live']} idVideo={idVideo} Merging command : {merge_cmd}")
                                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Merging command : {merge_cmd}", 'normal')                                               
                                                    merge_audio_video = subprocess.Popen(merge_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
                                                    merge_audio_video.wait()
                                                    
                                                    if merge_audio_video.returncode == 0 and os.path.isfile(mp4file) is True:
                                                        print(f"id_live={live['id_live']} idVideo={idVideo} Merging audio and video stream succeeded for record={record}, mp4file={mp4file}")
                                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Merging audio and video stream succeeded for record={record}, mp4file={mp4file}", 'normal')                                           
                                                        mp4files.append(mp4file)
                                                    else:
                                                        print(f"id_live={live['id_live']} idVideo={idVideo} Merging audio and video stream encountered a problem for record={record}. merge_audio_video.returncode={merge_audio_video.returncode}, isfile={os.path.isfile(mp4file)} : {mp4file}")
                                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Merging audio and video stream encountered a problem for record={record}. merge_audio_video.returncode={merge_audio_video.returncode}, isfile={os.path.isfile(mp4file)} : {mp4file}", 'normal')
                                                        f_files_without_merge.append(fragment_files)                        
                                        else:
                                            print(f"id_live={live['id_live']} idVideo={idVideo} Most recent fragment file is not older than {self.settings['process_video']['seconds_before_action']}, we skip")
                                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Most recent fragment file is not older than {self.settings['process_video']['seconds_before_action']}, we skip", 'normal')
                                            exitLive = True                                                                                       
                                            
                        if exitLive is True:
                            continue
                                               
                        # For yt-dlp, check if there are still some fragment files with no XXX.mp4
                        if lastRecord['recording_live_tool'] == 'yt-dlp':
                            if len(f_files_without_merge) > 0:
                                print(f"id_live={live['id_live']} idVideo={idVideo} There are fragment files with no terminated mp4 merge, we don't merge files automatically. Fragment files={f_files_without_merge}")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} There are fragment files with no terminated mp4 merge, we don't merge files automatically. Fragment files={f_files_without_merge}", 'normal')
                                params = {'status_merging_all': 'need_to_fix'}
                                self.update_live(db, live, params)                            
                                continue
                                               
                        # For yt-dlp, check if there are still mp4 in MPEG-TS format
                        if lastRecord['recording_live_tool'] == 'yt-dlp':
                            if len(mp4_mpegts_files) > 0:
                                print(f"id_live={live['id_live']} idVideo={idVideo} There are mp4 files that are still in MPEG-TS format, we don't merge files automatically. MP4 MPEG-TS files={mp4_mpegts_files}")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} There are mp4 files that are still in MPEG-TS format, we don't merge files automatically. MP4 MPEG-TS files={mp4_mpegts_files}", 'normal')
                                params = {'status_merging_all': 'need_to_fix'}
                                self.update_live(db, live, params)                            
                                continue
                        
                        # For streamlink, check if there's still at leat one .ts file for this stream
                        # We let this script try again this stream in the future
                        if lastRecord['recording_live_tool'] == 'streamlink':
                            if len(tsfiles) > 0:
                                print(f"id_live={live['id_live']} idVideo={idVideo} There's still at least one .ts file, we don't merge. tsfiles : {tsfiles}")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} There's still at least one .ts file, we don't merge. tsfiles : {tsfiles}", 'normal')
                                continue
                        
                        # To merge mp4s, we need more than one mp4 file. If only one mp4, we only rename .001.mp4 to .mp4 and exit
                        # mp4 files are sorted by id_record ASC
                        if len(mp4files) == 0:
                            print(f"id_live={live['id_live']} idVideo={idVideo} No mp4 file found, we skip")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} No mp4 file found, we skip", 'normal')
                            params = {'status_merging_all': 'not_needed'}
                            self.update_live(db, live, params)
                            continue
                        # We rename the only 001.mp4 to .mp4 if it's older than seconds_before_action seconds
                        elif len(mp4files) == 1:
                            print(f"id_live={live['id_live']} idVideo={idVideo} One mp4 found {mp4files[0]}, we will see if we can rename it")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} One mp4 found {mp4files[0]}, we will see if we can rename it", 'normal')
                            
                            if os.path.isfile(mp4files[0]):
                                timestamp_now = datetime.now().timestamp()
                                time_diff_seconds = timestamp_now - os.path.getmtime(mp4files[0])
                                if time_diff_seconds > self.settings['process_video']['seconds_before_action']:
                                    if not os.path.isfile(resultmp4file):                            
                                        print(f"id_live={live['id_live']} idVideo={idVideo} We rename mp4 file {mp4files[0]}")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} We rename mp4 file {mp4files[0]}", 'normal')
                                        os.rename(mp4files[0], resultmp4file)
                                        params = {'status_merging_all': 'finished'}
                                    else:
                                        print(f"id_live={live['id_live']} idVideo={idVideo} {resultmp4file} already exists, we don't rename it")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} {resultmp4file} already exists, we don't rename it", 'normal')
                                        params = {'status_merging_all': 'not_needed'}
                                    
                                    self.update_live(db, live, params)
                                else:
                                    print(f"id_live={live['id_live']} idVideo={idVideo} mp4 file is not older than {self.settings['process_video']['seconds_before_action']} seconds, we do not rename mp4 file : {mp4files[0]}")
                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} mp4 file is not older than {self.settings['process_video']['seconds_before_action']} seconds, we do not rename mp4 file : {mp4files[0]}", 'normal')
                            continue
                                                  
                        # Check if there's not already a {idVideo}.mp4 file present
                        if os.path.isfile(resultmp4file):
                            print(f"id_live={live['id_live']} idVideo={idVideo} one final .mp4 is already present, we don't merge. resultmp4file : {resultmp4file}")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} one final .mp4 is already present, we don't merge. resultmp4file : {resultmp4file}", 'normal')
                            params = {'status_merging_all': 'not_needed'}                   
                            self.update_live(db, live, params)
                            continue

                        # Check if last XXX.mp4 recorded is older than seconds_before_action seconds
                        lastmp4file_recorded = mp4files[-1]
                        if os.path.isfile(lastmp4file_recorded):
                            timestamp_now = datetime.now().timestamp()
                            time_diff_seconds = timestamp_now - os.path.getmtime(lastmp4file_recorded)
                            if time_diff_seconds <= self.settings['process_video']['seconds_before_action']:
                                print(f"id_live={live['id_live']} idVideo={idVideo} Last mp4 recorded file {lastmp4file_recorded} is only {time_diff_seconds} seconds old, we skip")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Last mp4 recorded file {lastmp4file_recorded} is only {time_diff_seconds} seconds old, we skip", 'normal')
                                continue
                            
                        # *************** Merging mp4 files ******************
                        # We verify that most recent mp4 file is older than seconds_before_action                        
                        recent_mp4file = sorted(mp4files, key=os.path.getmtime, reverse=True)[0]
                        timestamp_now = datetime.now().timestamp()
                        time_diff_seconds = timestamp_now - os.path.getmtime(recent_mp4file)
                        
                        if time_diff_seconds <= self.settings['process_video']['seconds_before_action']:
                            print(f"id_live={live['id_live']} idVideo={idVideo} Last mp4 recorded file {recent_mp4file} is only {time_diff_seconds} seconds old, we skip")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Last mp4 recorded file {recent_mp4file} is only {time_diff_seconds} seconds old, we skip", 'normal')
                            continue
                        
                        # Everything is OK, we merge mp4 files
                        print(f"id_live={live['id_live']} idVideo={idVideo} Merge process of all mp4 is needed")
                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Merge process of all mp4 is needed", 'normal')
                        
                        mergeThread = threading.Thread(target=self.merge_mp4files, args=(live, mp4files))
                        mergeThreadList.append(mergeThread)
                        mergeThread.start()                       
                    else:
                        print(f"id_live={live['id_live']} idVideo={idVideo} {len(proc_record_live_tool_running)} processes of {lastRecord['recording_live_tool']} are still running, we skip video processing. Informations={proc_record_live_tool_running}")
                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} {len(proc_record_live_tool_running)} processes of {lastRecord['recording_live_tool']} are still running, we skip video processing. Informations={proc_record_live_tool_running}", 'normal')
                else:
                    print(f"id_live={live['id_live']} idVideo={idVideo} Stream is still up on Youtube, we skip video processing")
                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Stream is still up on Youtube, we skip video processing", 'normal')

            # Wait for all mp4 merges to finish
            for mergeThread in mergeThreadList:
                mergeThread.join()
            
        # Close Mysql connection
        try:
            connection.close()
        except mysql.connector.Error as ex:
            pass
        
    def process_chats(self):
        print("Process chat files")
        
        if self.settings['process_chat']['enabled'] is False:
            print(f"Processing of chat files is disabled")
            self.writelog(f"Processing of chat files is disabled", 'normal')
            return
        
        try:
            db = Database(self.settings['params_database'])
            connection = db.getConnection()
        except Exception as e:
            print(f"[x] Error connecting to database : {e}")
            self.writelog(f"[x] Error connecting to database : {e}", 'normal')
            self.exitProgram()
            
        try:
            connection = db.getConnection()
            cursor = connection.cursor(prepared=True, dictionary=True)
            select_livesC_query = """SELECT * FROM lives, chats WHERE lives.id_live = chats.id_live
            AND lives.status_rename_chat IS NULL
            ORDER BY lives.id_live, chats.id_chat ASC"""
            params = {}
            cursor.execute(select_livesC_query, params)
            lives_chats_todo = cursor.fetchall()
            if len(lives_chats_todo) == 0:
                print("No live needs processing on chat files")
                self.writelog("No live needs processing on chat files", 'normal')
            else:
                # Assemble an array with lives as parents and chats as children
                lives_chats_todo = self.arrangeListChats(lives_chats_todo)
            cursor.close()
        except mysql.connector.Error as ex:
            print(f"[x] Mysql Error SELECT lives with chats with renaming to check : {ex}")
            self.writelog(f"[x] Mysql Error SELECT lives with chats with renaming to check : {ex}", 'normal')
            self.exitProgram()

        if len(lives_chats_todo) > 0:
            print("Browse lives with operations to do on chat files")
            self.writelog("Browse lives with operations to do on chat files", 'normal')

            # Loop on lives where chat files hasn't been processed
            for live in lives_chats_todo:
                url = "https://www.youtube.com/watch?v=" + live['idVideo']
                idVideo = live['idVideo']
                isRunning = False
                
                print('\n')
                print(f"id_live={live['id_live']} idVideo={idVideo} Some chat files hasn't been processed")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Some chat files hasn't been processed", 'normal')

                # Get last chat of live from DB
                lastChat = live['chats'][len(live['chats']) - 1]
                print(f"id_live={live['id_live']} idVideo={idVideo} lastChat : {lastChat}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} lastChat : {lastChat}", 'normal')            
                resultchatfile = f"{self.settings['folder_recording']}chat_{live['idchannel']}.{idVideo}.txt"
                print(f"id_live={live['id_live']} idVideo={idVideo} resultchatfile : {resultchatfile}")
                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} resultchatfile : {resultchatfile}", 'normal')

                # Check if live is streaming right now from database. If info isn't available, we'll check on Youtube
                if live['dateEnd_YTB'] is None:
                    # Check if live is streaming right now from Youtube
                    # It can be replaced by a call to Youtube API V3 /videos or a call to YTB video url and get videoDetails->isLive
                    # 2 streams can be running at the same time on same channel
                    # Get last streams of channel
                    try:
                        streams = scrapetube.get_channel(live['idchannel'], content_type="streams", limit=30, cookies=self.settings['cookies'], sort_by="newest")
                        list_streams = list(streams)
                    except Exception as e:
                        print(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}")
                        self.writelog(f"[x] Error scrapetube /streams for idchannel={live['idchannel']} : {e}", 'normal')
                        continue
                        
                    for stream in list_streams:
                        if idVideo == stream['videoId'] and stream['is_live'] is True:
                            isRunning = True
                            break

                if isRunning is False:
                    # UPDATE live with dateEnd_YTB if empty
                    dateEnd_YTB = None
                    if live['dateEnd_YTB'] is None:
                        videosInfosURL = "https://www.googleapis.com/youtube/v3/videos?key=" + self.settings['YoutubeAPIV3']['youtubeKey'] + "&id=" + idVideo + \
                        "&part=snippet,contentDetails,statistics,liveStreamingDetails"
                        print(videosInfosURL)
                        try:
                            response = self.sessionGoogleApis.get(videosInfosURL, timeout=(3.05, 20))
                            videosInfosResponse = response.text
                            if response.status_code == 200:
                                video_json = json.loads(videosInfosResponse)       
                                item = video_json.get('items')[0]
                                actualEndTime = item.get('liveStreamingDetails').get('actualEndTime')
                                # Convert datetime iso 2025-12-06T17:30:42Z to 2025-12-06 17:30:42
                                actualEndTime_object = dateutil.parser.isoparse(actualEndTime)
                                dateEnd_YTB = actualEndTime_object.astimezone(self.tzinfo).strftime(self.settings['dateFormats']['dateDBString'])
                        except Exception as e:
                            # Not a problem if something's wrong in this request
                            print(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Error getting actualEndTime from Youtube API V3 videosInfosURL {videosInfosURL} : {e}", 'normal')
                    
                        if dateEnd_YTB is not None:
                            params['dateEnd_YTB'] = dateEnd_YTB
                            try:
                                connection = db.getConnection()
                                cursor = connection.cursor(prepared=True, dictionary=True)
                                update_live_query = 'UPDATE lives SET {values} WHERE id_live = {id_live}'.format(values=', '.join('{}=%s'.format(keys) for keys in params), id_live=live["id_live"])
                                cursor.execute(update_live_query, list(params.values()))
                                connection.commit()
                                cursor.close()
                            except mysql.connector.Error as ex:
                                print(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}")
                                self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Mysql Error UPDATE live with dateEnd_YTB if empty : {ex}", 'normal')
                                self.exitProgram()

                    # Check if all processes of chat_downloader for this live have terminated
                    proc_chat_running = []
                    for chat in live['chats']:
                        if chat['chat_pid'] is not None and psutil.pid_exists(chat['chat_pid']) is True:
                            try:
                                proc = psutil.Process(chat['chat_pid'])
                                if (proc.cmdline()[1] == self.settings['tools']['path_chat_downloader'] + 'chat_downloader'
                                and url in proc.cmdline()
                                and any(arg.startswith(f"{self.settings['folder_recording']}chat_{live['idchannel']}.{idVideo}.{chat['filenumber']}.txt") for arg in proc.cmdline())
                                ):
                                    proc_chat_running.append({
                                        "chat": chat,
                                        "process": {
                                            "pid": proc.pid,
                                            "name": proc.name(),
                                            "status": proc.status(),
                                            "create_time": datetime.fromtimestamp(proc.create_time(), self.tzinfo).strftime(self.settings['dateFormats']['dateString'])
                                        }
                                    })
                            except Exception as e:
                                print(f"[x] id_live={live['id_live']} idVideo={idVideo} Impossible to get chat_downloader process (PID={chat['chat_pid']}) informations for chat recording : {e}")
                                self.writelog(f"[x] id_live={live['id_live']} idVideo={idVideo} Impossible to get chat_downloader process (PID={chat['chat_pid']}) informations for chat recording : {e}", 'normal')
                                # We continue normally            

                    if len(proc_chat_running) == 0:
                        chatfiles = []
                        for chat in live['chats']:
                            chatfile = f"{self.settings['folder_recording']}chat_{live['idchannel']}.{idVideo}.{chat['filenumber']}.txt"
                            if os.path.isfile(chatfile):
                                print(f"id_live={live['id_live']} idVideo={idVideo} chat file present : {chatfile}")
                                self.writelog(f"id_live={live['id_live']} idVideo={idVideo} chat file present : {chatfile}", 'normal')
                                chatfiles.append(chatfile)
                        
                        update_status_rename_chat = False
                        params = {}                
                        # Warning, dont't rename chat file too soon as viewers can still write message after stream ended on YTB (5 minutes or so)
                        # If we have only one chat file, we rename it without filenumber
                        if len(chatfiles) == 0:
                            print(f"id_live={live['id_live']} idVideo={idVideo} no chat file has been found")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} no chat file has been found", 'normal')
                            update_status_rename_chat = True
                            params['status_rename_chat'] = 'not_needed'
                        
                        # We wait seconds_before_action before doing something
                        elif len(chatfiles) == 1:
                            print(f"id_live={live['id_live']} idVideo={idVideo} One chat file found : {chatfiles[0]}")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} One chat file found : {chatfiles[0]}", 'normal')
                            if os.path.isfile(chatfiles[0]):
                                timestamp_now = datetime.now().timestamp()
                                time_diff_seconds = timestamp_now - os.path.getmtime(chatfiles[0])
                                if time_diff_seconds > self.settings['process_chat']['seconds_before_action']:
                                    if not os.path.isfile(resultchatfile):
                                        print(f"id_live={live['id_live']} idVideo={idVideo} We rename chat file : {chatfiles[0]}")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} We rename chat file : {chatfiles[0]}", 'normal')
                                        os.rename(chatfiles[0], resultchatfile)
                                        update_status_rename_chat = True
                                        params['status_rename_chat'] = 'finished'
                                    else:
                                        print(f"id_live={live['id_live']} idVideo={idVideo} Chat filename already exists, we don't rename chat file : {chatfiles[0]}")
                                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Chat filename already exists, we don't rename chat file : {chatfiles[0]}", 'normal')
                                        update_status_rename_chat = True
                                        params['status_rename_chat'] = 'not_needed'
                                else:
                                    print(f"id_live={live['id_live']} idVideo={idVideo} Chat file is not older than {self.settings['process_chat']['seconds_before_action']} seconds, we do not rename chat file : {chatfiles[0]}")
                                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Chat file is not older than {self.settings['process_chat']['seconds_before_action']} seconds, we do not rename chat file : {chatfiles[0]}", 'normal')
                                    update_status_rename_chat = False
                        
                        # If more than one chat file, we don't rename and let the user check manually where all chat messages are
                        elif len(chatfiles) > 1:
                            print(f"id_live={live['id_live']} idVideo={idVideo} More than one chat file, we don't do anything")
                            self.writelog(f"id_live={live['id_live']} idVideo={idVideo} More than one chat file, we don't do anything", 'normal')
                            update_status_rename_chat = True
                            params['status_rename_chat'] = 'not_needed'
                            
                        # UPDATE status_rename_chat
                        if update_status_rename_chat is True:
                            self.update_live(db, live, params)
                    else:                       
                        print(f"id_live={live['id_live']} idVideo={idVideo} {len(proc_chat_running)} processes of chat_downloader are still running, we skip chat processing. Informations={proc_chat_running}")
                        self.writelog(f"id_live={live['id_live']} idVideo={idVideo} {len(proc_chat_running)} processes of chat_downloader are still running, we skip chat processing. Informations={proc_chat_running}", 'normal')
                else:
                    print(f"id_live={live['id_live']} idVideo={idVideo} Stream is still up on Youtube, we skip chat processing")
                    self.writelog(f"id_live={live['id_live']} idVideo={idVideo} Stream is still up on Youtube, we skip chat processing", 'normal')
                            
        # Close Mysql connection
        try:
            connection.close()
        except mysql.connector.Error as ex:
            pass
        
    # *************** Main program ******************
    def main(self):
        print("Starting program")
        self.writelog("Starting program")
        self.initDatabase()
        
        # SELECT lives where no video and chat operations has been done
        # If you want to do again a treatment on a live, clear "status_" fields in lives table
        
        # Possible cases :
        #   1- if "process_video" in settings is enabled :
        #       a- convert remaining .ts files in .mp4
        #       b- convert remaining .mp4 in MPEG-TS format in MPEG-4
        #       c- merge .mp4 files in one .mp4
        #       d- rename the only video_idVideo_XXX.mp4 to video_idVideo.mp4
        #       e- no renaming, no convert of .ts->.mp4, no merging of .mp4 to do

        #   2- if "process_chat" in settings is enabled :
        #       f- rename the only chat_idVideo_XXX.txt to chat_idVideo.txt
        #       g- no rename to do as no chat files at all or presence of several chat files (in this case, it's up to you to determine manually what to keep/merge)
        
        #   3- if "download_files" in settings is enabled :
        #       h- download files of video
        
        process_videos_Thread = threading.Thread(target=self.process_videos)
        process_videos_Thread.start()
        process_chats_Thread = threading.Thread(target=self.process_chats)
        process_chats_Thread.start()
        process_download_videos_not_processed_Thread = threading.Thread(target=self.process_download_videos_not_processed)
        process_download_videos_not_processed_Thread.start()                       
        process_download_videos_processed_Thread = threading.Thread(target=self.process_download_videos_processed)
        process_download_videos_processed_Thread.start()                       
        
        process_videos_Thread.join()
        process_chats_Thread.join()
        process_download_videos_not_processed_Thread.join()
        process_download_videos_processed_Thread.join()
        
                
        print("Execution was OK")
        self.writelog("Execution was OK")
        print("Ending program")
        self.writelog("Ending program")
        self.clean()

if __name__ == "__main__":
    settings = {
        # Youtube
        'YoutubeAPIV3': { # Youtube Data API V3 can be used to get endtime of streams
            'enabled': True, # attribute not used, Youtube Data API V3 is always used right now
            'youtubeKey': '' # YouTube API Key from Google Cloud, see https://helano.github.io/help.html
        },
        'cookies' : '', # path of cookie file, or '' or None to disable
        # Format
        'tz': 'Europe/Paris',
        'dateFormats': {'dateString': '%d/%m/%Y %H:%M:%S', 'dateDBString': '%Y-%m-%d %H:%M:%S', 'dateFileString': '%d%m%Y%H%M%S'},
        # Converting and renaming
        'folder_recording': os.path.dirname(os.path.realpath(__file__)) + '/files/', # Add / at the end
        'tools':
            {'path_streamlink': '', # Add / at the end
            'path_yt-dlp' : '', # Add / at the end
            'path_ffmpeg': os.path.dirname(os.path.realpath(__file__)) + '/', # Add / at the end, same directory for ffmpeg and ffprobe
            'path_chat_downloader': '' # Add / at the end
        },
        'process_video': {
            'enabled' : True,
            'seconds_before_action': 60*5 # 5 minutes // If streamlink is used, must be > "stream-timeout" from record_channel.py, plus let record_channel.py the time to convert .ts in mp4
        },
        'process_chat': {
            'enabled' : True,
            'seconds_before_action': 60*10 # 10 minutes
        },
        'download_files_not_processed' : {
            'enabled' : True,
            'yt-dlp_options': ['-S', 'res:480',
            '-f', 'bestvideo+bestaudio/best',
            '--remote-components', 'ejs:github', '--js-runtimes', 'deno:',  # Put path of deno folder
            '--retries', '40', '--fragment-retries', '40', '--socket-timeout', '300',
            '-v', '-k', '-o', os.path.dirname(os.path.realpath(__file__)) + '/files/' + 'temp_%(id)s %(title)s.%(ext)s',
            '--match-filter', 'live_status=post_live',
            '--no-part', '--merge-output-format', 'mp4',
            '--extractor-args', 'youtube:player-client=default,web_embedded,mweb' #See https://github.com/yt-dlp/yt-dlp/issues/16862#issuecomment-4642619967
            ]
        },        
        'download_files_processed' : {
            'enabled' : True,
            'yt-dlp_options': ['-S', 'res:480',
            '-f', 'bestvideo+bestaudio/best',
            '--remote-components', 'ejs:github', '--js-runtimes', 'deno:',  # Put path of deno folder
            '--retries', '40', '--fragment-retries', '40', '--socket-timeout', '300',
            '-v', '-k', '-o', os.path.dirname(os.path.realpath(__file__)) + '/files/' + '%(id)s %(title)s.%(ext)s',
            '--match-filter', 'live_status=was_live', # To avoid downloading livestream still in post_live status ("Video is in Post-Live Manifestless mode")            
            '--no-part', '--merge-output-format', 'mp4',
            '--extractor-args', 'youtube:player-client=default,web_embedded,mweb' #See https://github.com/yt-dlp/yt-dlp/issues/16862#issuecomment-4642619967
            ]
        },        
        # MySQL connection
        'params_database': {'mysql_host': '', 'mysql_database': '',
        'mysql_user': '',
        'mysql_pwd': ''},
        # Debug
        'level_debug_selected': 'debug' # 'debug' or 'normal' for minimal log
    }
    
    program = Program(settings)
    program.main()

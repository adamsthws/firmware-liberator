# A model of OpenBeken's two-network switching and this project's driver

It compiles OpenBeken's own functions and the driver's, as they stand, over a small stand-in for the SDK's supplicant: a scan
1 s after a try, then every 6 s. It gave the times of tries seen in an emulator run (5, 11, 17, 23, 29, 45, 60, 75 s).

Make beside `model.c`, from the sources the tool builds from:
- `ssid.inc`: OpenBeken's `g_SSIDactual` and `g_SSIDSwitchCnt` declarations (src/user_main.c);
- `switch.inc`: its `CheckForSSID12_Switch()` (src/user_main.c);
- `status.inc`: its `Main_OnWiFiStatusChange()` (src/user_main.c), with access_point_client.patch applied;
- `driver.inc`: from tools/beken/openbeken/drv_autoflash.c, from `AUTOFLASH_TRIES_FROM_S` to the end of `autoflash_work_own_network`.

    gcc -w -I. -Idevices/shared-esphome -DDRIVER='"driver.inc"' model.c -o model
    # off1 on1 off2 on2 wrong1 tell until drv loud firsttry: network 1 away from off1 to on1, network 2 likewise
    ./model 9 129 0 99999 0 0 4000 1 1 5      # joined, lost at 9 s for 120 s, no second network: never back
    for L in $(seq 7 60); do ./model $L $((L+120)) 0 99999 0 0 4000 1 0 5 | grep -q "on 0" && echo "never back: $L"; done

## The fix tried

```diff
--- driver.inc (as on main)
+++ fixed.inc (tried in the model alone)
@@ -23,10 +23,11 @@
 	static int opened;   // here
 	static int joined;   // once, since the start
 	const int up = uap_ip_is_start();
-	joined = joined || autoflash_on_the_wifi();
+	const int on = autoflash_on_the_wifi();
+	joined = joined || (on && g_secondsElapsed >= AUTOFLASH_TRIES_FROM_S);
 	if (up && !opened)
 		return;
-	switch (own_network_step(&own, g_secondsElapsed, joined, up)) {
+	switch (own_network_step(&own, g_secondsElapsed, on, up)) {
 	case OWN_NETWORK_OPEN:
 		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashOwnNetwork: opens");
 		opened = 1;
```

## model.c

```c
// OpenBeken's own Wi-Fi code and the driver's, as they stand (*.inc), over a stand-in for the SDK's supplicant:
// a scan 1 s after a try, then every 6 s; a network there is joined (addressed 1 s on); a loss is told after `tell` s.
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>
#include "own_network.h"
#define ALLOW_SSID2 1
#define SSID_USE_SSID1 0
#define SSID_USE_SSID2 1
#define PLATFORM_BEKEN 1
#define PLATFORM_BEKEN_NEW 1
enum {WIFI_STA_CONNECTING,WIFI_STA_DISCONNECTED=2,WIFI_STA_AUTH_FAILED,WIFI_STA_CONNECTED,WIFI_AP_CONNECTED,WIFI_AP_FAILED};
#define ADDLOGF_INFO(...) 
#define ADDLOG_INFO(...)
#define CFG_HasFlag(x) 0
#define HAL_DisableEnhancedFastConnect()
#define FV_UpdateStartupSSIDIfChanged_StoredValue(x)
#define HAL_GetWiFiBSSID(x)
#define HAL_GetWiFiChannel(x)
#define CFG_DeviceGroups_GetName() ""
#define ScheduleDriverStart(a,b)
#define DRV_SSDP_Active 0
#define DRV_MDNS_Active 0
int g_secondsElapsed,g_connectToWiFi,g_bHasWiFiConnected,g_bHasStationConnected,g_timeSinceLastPingReply,bSafeMode,g_newWiFiStatus;
char g_wifi_bssid[6]; char g_wifi_channel;
static const char*CFG_GetWiFiSSID2(void){return "two";}
static int running,scan_at,ipstart,addr,got_at,target; static int tell_at=-1;
static void HAL_DisconnectFromWifi(void){running=0;ipstart=addr=0;}
#include "ssid.inc"
#include "switch.inc"
#include "status.inc"
static int loud,tries,asked;
void Main_ConnectToWiFiNow(){CheckForSSID12_Switch();target=g_SSIDactual;running=1;ipstart=addr=0;tell_at=-1;asked=0;scan_at=g_secondsElapsed+1;tries++;if(loud)printf(" %d:%d",g_secondsElapsed,target+1);}
typedef struct{char ip[16];}IPStatusTypedef;
#define BK_STATION 1
#define BK_SOFT_AP 0
static int ap;
static int sta_ip_is_start(void){return ipstart;}
static int uap_ip_is_start(void){return ap;}
static void bk_wlan_stop(int x){(void)x;ap=0;}
static void HAL_SetupWiFiOpenAccessPoint(const char*n){(void)n;ap=1;}
static const char*CFG_GetDeviceName(void){return "x";}
static int autoflash_on_the_wifi(void){return ipstart&&addr;}
#include DRIVER
// net n there at t: until off[n], and from on[n]; wrong[n]: its password is refused 5 s after
static int off[2],on[2],wrong[2],drv=1,tell;
static int there(int n,int t){return t<off[n]||t>=on[n];}
static int run(int until,int first_try){
  int lastj=-1,ever=0; g_connectToWiFi=first_try;
  for(int t=1;t<until;t++){ g_secondsElapsed=t;
    if(g_connectToWiFi){g_connectToWiFi--; if(!g_connectToWiFi&&!g_bHasWiFiConnected)Main_ConnectToWiFiNow();}
    if(running){
      if(ipstart&&!there(target,t)){ if(tell_at<0){ipstart=addr=0;tell_at=t+tell;} }
      if(tell_at>=0){ if(t>=tell_at){tell_at=-1;Main_OnWiFiStatusChange(WIFI_STA_DISCONNECTED);} }
      else if(ipstart&&!addr&&t>=got_at){addr=1;Main_OnWiFiStatusChange(WIFI_STA_CONNECTED);}
      else if(!ipstart&&t>=scan_at){
        if(there(target,t)&&!wrong[target]){ipstart=1;got_at=t+1;}
        else if(wrong[target]&&there(target,t)&&!asked){asked=1;scan_at=t+4;} else {asked=0;Main_OnWiFiStatusChange(WIFI_STA_DISCONNECTED);scan_at=t+6;}
      } }
    if(drv)autoflash_work_own_network(0);
    int j=autoflash_on_the_wifi()?target+1:0; if(j!=lastj&&loud)printf(" [%d: on %d]",t,j); lastj=j; ever|=j; }
  return lastj; }
int main(int c,char**v){ // off1 on1 off2 on2 wrong1 tell until drv loud firsttry
  (void)c;off[0]=atoi(v[1]);on[0]=atoi(v[2]);off[1]=atoi(v[3]);on[1]=atoi(v[4]);wrong[0]=atoi(v[5]);tell=atoi(v[6]);drv=atoi(v[8]);loud=atoi(v[9]);
  int r=run(atoi(v[7]),atoi(v[10])); printf("%s-> on %d at the end, %d tries, own network %s\n",loud?"\n":"",r,tries,ap?"open":"closed"); return 0;}
```

from bs4 import BeautifulSoup
import json
import os
import ipaddress
import subprocess
from typing import TypeIs, TypedDict, cast
from enum import Enum

from rich.console import Console

console = Console()

type JSON = dict[str, JSON] | list[JSON] | str | int | float | bool | None

class SanitizedConfig(TypedDict):
    target: list[str]
    flags: list[str]
    ping_scan_flags: list[str]
    timeout:int
    scan:bool

NMAP_CONFIGURATION_FILE = "./nmap.json"
NMAP_LASTKNOWNGOOD_FILE = "./nmap.lastknowngood.json"
APPROVED_FLAGS = [
    "-T0",
    "-T1",
    "-T2",
    "-T3",
    "-T4",
    "-T5",
    "-A",
    "-v",
    "-vv",
    "-vvv",
    "-sS",
    "-sU",
    "-p-",
    "-Pn",
    "-sn",
    "-F",
    "-sV",
    "-O",
    "--version-light",
    "--traceroute",
]
APPROVED_FLAGS_WITH_ARGUMETNS = [
    "--max-rate",
    "-p"
]

class DEFAULT_SCANS(Enum):
    NO_DEFAULT = 0
    INTENSE = 1
    INTENSE_AND_UDP = 2
    INTENSE_ALL_TCP = 3
    PING_SCAN = 4
    QUICK = 5
    QUICK_PLUS = 6
    QUICK_TRACEROUTE = 7
    REGULAR = 8

DEFAULT_TIMEOUT: dict[DEFAULT_SCANS, int] = {
    DEFAULT_SCANS.INTENSE: 300,
    DEFAULT_SCANS.INTENSE_AND_UDP: 2700,
    DEFAULT_SCANS.INTENSE_ALL_TCP: 1200,
    DEFAULT_SCANS.PING_SCAN: 5,
    DEFAULT_SCANS.QUICK: 20,
    DEFAULT_SCANS.QUICK_PLUS: 90,
    DEFAULT_SCANS.QUICK_TRACEROUTE: 5,
    DEFAULT_SCANS.REGULAR: 120,
}

#* __________ Accessing Configurationfiles __________
def load_json(path: str) -> JSON:
    if not os.path.isfile(path):
        return None

    with open(path, encoding="utf-8") as file:
        return cast(JSON, json.load(file))

def is_config_file_valid(config: JSON) -> TypeIs[dict[str, JSON]]:
    if not isinstance(config, dict):
        return False

    if "target" not in config or not isinstance(config["target"], list):
        config["target"] = []

    if "flags" not in config or not isinstance(config["flags"], list):
        config["flags"] = []


    return True

def load_and_check_config_file():
    config_file = load_json(NMAP_CONFIGURATION_FILE)

    if config_file is not None:
        console.print("[[cyan]i[/]] User configuration file loaded")
        if is_config_file_valid(config_file):
            console.print("[[cyan]i[/]] User configuration file valid")
            return config_file
        else:
            console.print("[[orange3]~[/]] [orange3] FAILURE: User configuration file not valid [/]")
    else:
        console.print("[[orange3]~[/]] [orange3] FAILURE: User configuration file not found [/]")

    config_file = load_json(NMAP_LASTKNOWNGOOD_FILE)
    
    if config_file is not None:
        console.print("[[cyan]i[/]] Last known good configuration file loaded")
        if is_config_file_valid(config_file):
            console.print("[[cyan]i[/]] Last known good configuration file valid")
            return config_file
        else:
            console.print("[[red bold]![/]] [red] ERROR: No configuration valid [/]")
            exit(1)
    else:
        console.print("[[red bold]![/]] [red] ERROR: No configuration file found [/]")
        exit(1)

def sanitize_json(json_file:dict[str, JSON]) -> SanitizedConfig:
    timeout = json_file.get("timeout")
    scan = json_file.get("scan")

    return {
        "target": approve_targets(json_file["target"]),
        "flags": approve_flags(json_file["flags"]),
        "ping_scan_flags": approve_flags(json_file["ping-scan-flags"]),
        "timeout": timeout if type(timeout) is int else -1,
        "scan": scan if type(scan) is bool else False,
    }

def approve_targets(target_list:JSON)-> list[str]:
    approved_target_list :list[str]= []
    if not isinstance(target_list, list): return approved_target_list

    for target in target_list:
        if not isinstance(target, str): continue

        #if starting with a dash: reject immediately
        if target[0] == "-":
            continue

        #Check if its an IP Adress
        try:
            _ = ipaddress.ip_address(target)
            approved_target_list.append(target)
            continue
        except: 
            # Check if its a subnet
            try:
                _ = ipaddress.ip_network(target, False)
                approved_target_list.append(target)
                continue
            except ValueError:
                console.print("[white]-[/]] skipped ", target, " is not a valid target")
                continue


        
    return approved_target_list


def approve_flags(flag_list:JSON)-> list[str]:
    approved_flag_list:list[str] = []
    if isinstance(flag_list, list):
        for flag in flag_list:
            if not isinstance(flag, str): continue
            if flag in APPROVED_FLAGS:
                approved_flag_list.append(flag)
            elif flag.split("=")[0] in APPROVED_FLAGS_WITH_ARGUMETNS:
                approved_flag_list.append(flag)
    return approved_flag_list



#*__________ Preparing for Scan __________ 
def set_timeout(user_timeout:int, default_scan:DEFAULT_SCANS)-> int:
    #-1 means the user did not implement a custom timeout
    if user_timeout <= 0:
        if default_scan != DEFAULT_SCANS.NO_DEFAULT:
            return DEFAULT_TIMEOUT[default_scan]
        else:
            console.print("[[orange3 bold]![/]] [yellow] WARNING: No timeout set. Timeout will be infinite [/] ") 
            return -1 # -1 meaning there is no timeout
    else:
        if default_scan != DEFAULT_SCANS.NO_DEFAULT:
            if user_timeout < DEFAULT_TIMEOUT[default_scan] - 10000 or user_timeout > DEFAULT_TIMEOUT[default_scan] + 10000:
                console.print("[[orange3]~[/] WARNING: Set user Timeout is not in recommended range.")
        
        return user_timeout

#* __________ Scanning __________
def scan(config_file:SanitizedConfig, user_timeout:int):
    #* Steps of a Scan
    # A simple ping scan to determine the available targets
    scan_for_active_devices(config_file["target"], config_file["ping_scan_flags"])
    active_devices = read_active_devices_xml("ping_scan.xml")
    if active_devices == None:
        return # todo implement what happens if there are no active devices
    
    #get the new target list
    targets:list[str] = []
    for target in active_devices.find_all("address"):
        targets.append(str(target["addr"]))

    # Scanning of the devices with the scan type. one device at the time
    scan = ["nmap"]
    scan.extend(config_file["flags"])
    scan.extend(targets)

    timeout= -1 
    default_scan = check_if_default_scan(config_file["flags"])
    if user_timeout == -1:
        if default_scan != DEFAULT_SCANS.NO_DEFAULT:
            timeout=DEFAULT_TIMEOUT[default_scan]
    else:
        if default_scan != DEFAULT_SCANS.NO_DEFAULT:
            if user_timeout < DEFAULT_TIMEOUT[default_scan] - 300:
                console.print("[[orang3]![/]] WARNING: Timeout might be to low")
        timeout = user_timeout
            

    try:
        console.print(str("[[cyan]i[/]] Nmap scan started with command: " + str(scan) + " timeout is: " + str(timeout)))
        test = subprocess.run(scan, capture_output=True, text=True, timeout=timeout)
        console.print("DEBUG: ", test)
    except TimeoutError:
        console.print("[[red bold]![/]] [red] ERROR: Nmap scan timed out[/]")
    except Exception as e:
        error_string = "[[red bold]![/]]] [red] ERROR: " + str(e) + "[/]"
        console.print(error_string)

    # save the XML for this one device.
    return

def check_if_default_scan(flags:list[str])-> DEFAULT_SCANS:
    match flags:
        case ["-T4", "-A", "-v"]:
            return DEFAULT_SCANS.INTENSE
        case ["-sS", "-sU", "-T4", "-A", "-v"]:
            return DEFAULT_SCANS.INTENSE_AND_UDP
        case ["-p-", "-T4", "-A", "-v"]:
            return DEFAULT_SCANS.INTENSE_ALL_TCP
        case ["-sn"]:
            return DEFAULT_SCANS.PING_SCAN
        case ["-T4", "-F"]:
            return DEFAULT_SCANS.QUICK
        case ["-sV", "-T4", "-O", "-F", "--version-light"]:
            return DEFAULT_SCANS.QUICK_PLUS
        case ["-sn", "--traceroute"]:
            return DEFAULT_SCANS.QUICK_TRACEROUTE
        case []:
            return DEFAULT_SCANS.REGULAR
        case _: 
            return DEFAULT_SCANS.NO_DEFAULT
        
def calculate_timeout(targets:list[str], multiplicator:int)-> int:
    number_of_ips = 0
    for target in targets:

        try:
            _ = ipaddress.ip_address(target)
            number_of_ips += 1
            continue
        except: 
            subnet = target.split("/")[1]
            usabble_hosts:int = (1 << (32 - int(subnet))) - 2
            number_of_ips += usabble_hosts
    timeout:int = number_of_ips * multiplicator
    return timeout

def scan_for_active_devices(targets:list[str], flags:list[str])-> None:
    ping_scan=["nmap", "-sn", "-oX", "ping_scan.xml"]
    ping_scan.extend(flags)
    ping_scan.extend(targets)
    
    timeout_pingscan = calculate_timeout(targets, DEFAULT_TIMEOUT[DEFAULT_SCANS.PING_SCAN])

    console.print(str("[[cyan]i[/]] Nmap scan started with command: " + str(ping_scan) + " timeout is: " + str(timeout_pingscan)))

    try:
        _ = subprocess.run(ping_scan, capture_output=True, text=True, timeout=timeout_pingscan)
    except TimeoutError:
        console.print("[[red bold]![/]] [red] ERROR: Nmap scan timed out[/]")
    except Exception as e:
        error_string = "[[red bold]![/]]] [red] ERROR: " + str(e) + "[/]"
        console.print(error_string)

def read_active_devices_xml(path:str)-> BeautifulSoup | None:
    xml_file = open(path, encoding="utf-8").read()    
    xml_data = BeautifulSoup(xml_file, "xml")

    hosts = xml_data.find("hosts")
    if hosts == None: return None
    elif hosts.has_attr("up"): 
        host_count = int(str(hosts["up"]))
        if host_count >= 0:
            return xml_data
    return None



if __name__ == "__main__":

    #* Accessing configurationfiles
    config_file = load_and_check_config_file()
    sanitized_config_file = sanitize_json(config_file)
    #* Preparing for scan
    timeout = set_timeout(sanitized_config_file["timeout"], DEFAULT_SCANS.NO_DEFAULT)
    #* Scan
    if sanitized_config_file["scan"]: scan(sanitized_config_file, timeout)
    else: exit(0)




# ________  ____  __      __  __  ________  ___    __  __  __  _____       ____  __     __     ________
#|  _____| |   | | |     | | / / |  _____| |   \  | | | | / / |  __ \     |   | | |    | |    |  _____|
#| |___   | /\ | | |     | |/ /  | |___    | |\ \ | | | |/ /  | |_| |    | /\ | | |    | |    | |___
#|  __|  | |_| | | |     |   \   |  __|    | | \ \| | |   \   | ___/    | |_| | | |    | |    |  __|
#| |    | ____ | | |___  | |\ \  | |_____  | |  \ | | | |\ \  | |\ \   | ____ | | |___ | |___ | |_____
#|_|   | |   | | |____|  |_| \_\ |______|  |_|   \__| |_| \_\ |_| \_\ | |   | | |____| |____| |______|

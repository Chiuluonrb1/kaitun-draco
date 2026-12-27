import getpass
from secrets_store import load_keys, save_keys, configured_status

def main():
    current = load_keys()
    print("THIET LAP KHO API KEY")
    print("De trong neu muon giu key cu.")
    print("Key se khong hien tren man hinh.")

    openai = getpass.getpass("OpenAI API key: ").strip()
    gemini = getpass.getpass("Gemini API key: ").strip()

    if openai:
        current["openai"] = openai
    if gemini:
        current["gemini"] = gemini

    if not current.get("openai") and not current.get("gemini"):
        print("Chua co key nao. Khong tao file.")
        return

    save_keys(current)
    status = configured_status()
    print("\nDa luu kho key an toan.")
    print("OpenAI:", "DA CAU HINH" if status["openai"] else "CHUA CO")
    print("Gemini:", "DA CAU HINH" if status["gemini"] else "CHUA CO")
    print("Gia tri key khong duoc hien thi.")

if __name__ == "__main__":
    main()

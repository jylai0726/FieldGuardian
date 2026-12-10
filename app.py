from farmguard.web import create_app
import logging

logging.getLogger('werkzeug').setLevel(logging.ERROR)

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)


"""Start the PaintScope desktop application:  python run_paintscope.py"""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from paintscope.gui import main
    main()

// RAM macros between logic. Tools that see the attribute ignore the model's body, and simulators use it.
(* blackbox *)
module test_ram_16x8 (
    (* clock *) input logic wclk,
    (* clock *) input logic rclk,
    input  logic we, re,
    input  logic [3:0] waddr, raddr,
    input  logic [7:0] wdata,
    output logic [7:0] rdata
);
    logic [7:0] words[16];
    // For the one that nothing writes.
    initial for (int i = 0; i < 16; i++) words[i] = 8'(i * 37 + 5);
    always @(posedge wclk) if (we) words[waddr] <= wdata;
    always @(posedge rclk) if (re) rdata <= words[raddr];
endmodule

// Without a header in the new style, on falling edges, and with bits that count up.
(* blackbox *)
module test_ram_4x2 (clk, a, d, q);
    (* clock *) input clk;
    input [0:1] a;
    input [0:1] d;
    output [0:1] q;
    reg [0:1] q;
    reg [0:1] words [0:3];
    always @(negedge clk) begin
        words[a] <= d;
        q <= words[a];
    end
endmodule

// Nothing uses this one, so it isn't a second design.
(* blackbox *)
module unused (input logic a);
endmodule

module bank (
    input  logic clk, write, read,
    input  logic [4:0] address,
    input  logic [7:0] data,
    output logic [7:0] result
);
    logic [7:0] lower, upper;
    logic was_upper;
    test_ram_16x8 low (.wclk(clk), .rclk(clk), .we(write && !address[4]), .re(read && !address[4]),
                       .waddr(address[3:0]), .raddr(address[3:0]), .wdata(data), .rdata(lower));
    test_ram_16x8 high (.wclk(clk), .rclk(clk), .we(write && address[4]), .re(read && address[4]),
                        .waddr(address[3:0]), .raddr(address[3:0]), .wdata(data), .rdata(upper));
    always_ff @(posedge clk) if (read) was_upper <= address[4];
    assign result = was_upper ? upper : lower;
endmodule

module macros (
    input  logic clk, only_ram_clk, write, read,
    input  logic [4:0] a, b,
    input  logic [7:0] data,
    output logic [8:0] sum,
    output logic [3:0] part,
    output logic [7:0] constant_address,
    output logic [1:0] falling, chained,
    output logic [7:0] unwritten
);
    logic [7:0] x, y;
    bank first (.clk, .write, .read, .address(a + b), .data(data ^ y), .result(x));
    bank second (.clk, .write(read), .read(write), .address(b), .data(data), .result(y));
    always_ff @(posedge clk) sum <= x + y;

    // Two clocks, of which nothing else uses one, and outputs that are only read in part.
    logic [7:0] word;
    test_ram_16x8 two (.wclk(clk), .rclk(only_ram_clk), .we(write), .re(1'b1), .waddr(a[3:0]), .raddr(b[3:0]),
                       .wdata(data), .rdata(word));
    assign part = word[6:3];

    test_ram_16x8 fixed (.wclk(clk), .rclk(clk), .we(write), .re(read), .waddr(4'd5), .raddr(4'd5),
                         .wdata({data[3:0], 4'b1010}), .rdata(constant_address));

    // Names that the netlist would like to use for gates and nets.
    logic [1:0] turned;
    logic unread;
    test_ram_4x2 u0 (.clk(only_ram_clk), .a(a[1:0]), .d(b[1:0]), .q({falling[0], falling[1]}));
    // One RAM right behind another, and a result that's only half used.
    test_ram_4x2 n0 (.clk(only_ram_clk), .a(falling), .d(a[4:3]), .q(turned));
    test_ram_4x2 u1 (.clk(only_ram_clk), .a(turned), .d({b[2], 1'b1}), .q({chained[1], unread}));
    assign chained[0] = turned[0];
    test_ram_4x2 ignored (.clk(only_ram_clk), .a(a[1:0]), .d(b[1:0]), .q());

    // The write port is switched off.
    test_ram_16x8 read_only (.wclk(1'b0), .rclk(clk), .we(1'b0), .re(read), .waddr(4'd0), .raddr(a[3:0]),
                             .wdata(8'd0), .rdata(unwritten));
endmodule
